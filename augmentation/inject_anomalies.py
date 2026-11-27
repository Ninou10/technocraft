"""
Anomaly injection for SATIM training data (training-time augmentation only).

Idea
----
Real labelled anomalies are scarce (7 episodes / 31 merchant-days). We create
extra, correctly-labelled anomaly EPISODES by taking a real merchant's full
history, cloning it as a *virtual merchant* (SYN-...), and breaking a window of
consecutive days in a controlled way.

Why clone instead of editing the real merchant in place?
  - The original rows and labels stay 100% untouched (spec: "official data only").
  - Each virtual merchant keeps a coherent time series, so rolling / weekday
    baselines behave exactly as they would on a real merchant.
  - Synthetic rows are flagged (is_synthetic=1) so they can be excluded from
    every evaluation: metrics must be computed on REAL labels only.

Injection strengths are calibrated on the real labelled episodes
(ratios vs the merchant's own normal median):
  DROP_VOLUME     tx count x0.0-0.7            3-8 days
  INTERRUPTION    0 transactions               1-6 days
  SPIKE_DECLINED  declined rate 55-80%         1-5 days
  SPIKE_AMOUNT    median amount x3.1-4.7       3-5 days
  ATYPICAL_SURGE  tx count x3.3-4.4, cancel 18-33%   3-5 days
Plus types NOT present in y_train but announced for the test set:
  CHANNEL_OUTAGE  one payment channel fails at several merchants on the same days
  PARTIAL_OUTAGE  activity stops at a given hour (terminal dies mid-day)

Usage
-----
python augmentation/inject_anomalies.py \
    --tx artifacts/X_train_clean.csv --labels Data/y_train_labels.csv \
    --out augmented --per-type 8 --systemic-events 3 --seed 42
"""
from __future__ import annotations

import argparse
import sys
from pathlib import Path

import numpy as np
import pandas as pd

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from pipeline.clean import flag_amount_outliers  # noqa: E402  (same rule as cleaning)

ACCEPTED, DECLINED, CANCELLED = "Accepted", "Declined", "Cancelled"

# type -> (min_len, max_len)
EPISODE_LEN = {
    "DROP_VOLUME": (3, 8),
    "INTERRUPTION": (1, 6),
    "SPIKE_DECLINED": (1, 5),
    "SPIKE_AMOUNT": (3, 5),
    "ATYPICAL_SURGE": (3, 5),
    "PARTIAL_OUTAGE": (1, 3),
}
MIN_HISTORY_DAYS = 21  # an episode needs >= 3 weeks of normal history before it


# --------------------------------------------------------------------------- #
# Injection primitives: each takes the rows of ONE merchant-day and returns
# the modified rows. Strength is drawn per episode, small jitter per day.
# --------------------------------------------------------------------------- #
def inj_drop(day: pd.DataFrame, rng, keep: float) -> pd.DataFrame:
    keep = float(np.clip(keep + rng.normal(0, 0.05), 0.0, 0.7))
    n_keep = int(round(len(day) * keep))
    return day.sample(n=n_keep, random_state=int(rng.integers(1 << 31))) if n_keep else day.iloc[0:0]


def inj_interruption(day: pd.DataFrame, rng, _=None) -> pd.DataFrame:
    return day.iloc[0:0]


def inj_partial_outage(day: pd.DataFrame, rng, _=None) -> pd.DataFrame:
    cut = int(rng.integers(8, 15))  # activity stops between 08:00 and 14:00
    return day[day["ts"].dt.hour < cut]


def inj_declined(day: pd.DataFrame, rng, rate: float) -> pd.DataFrame:
    day = day.copy()
    rate = float(np.clip(rate + rng.normal(0, 0.05), 0.5, 0.85))
    acc = day.index[day["transaction_status"] == ACCEPTED]
    target = int(round(len(day) * rate)) - int((day["transaction_status"] == DECLINED).sum())
    if target > 0 and len(acc):
        flip = rng.choice(acc, size=min(target, len(acc)), replace=False)
        day.loc[flip, "transaction_status"] = DECLINED
    return day


def inj_amount(day: pd.DataFrame, rng, factor: float) -> pd.DataFrame:
    day = day.copy()
    f = factor * rng.lognormal(0, 0.08, size=len(day))
    for c in ("amount", "amount_raw"):
        if c in day:
            day[c] = (day[c] * f).round(2)
    return day


def inj_surge(day: pd.DataFrame, rng, factor: float, pool: pd.DataFrame) -> pd.DataFrame:
    """Add (factor-1) x n extra transactions resampled from the merchant's own
    history, spread over the day, mostly from NEW cards, with elevated cancellations."""
    n_extra = int(round(len(day) * (factor - 1)))
    if n_extra <= 0 or pool.empty or day.empty:
        return day
    extra = pool.sample(n=n_extra, replace=True, random_state=int(rng.integers(1 << 31))).copy()
    day_start = day["ts"].dt.normalize().iloc[0]
    secs = rng.integers(0, 86400, size=n_extra)
    extra["ts"] = day_start + pd.to_timedelta(secs, unit="s")
    # the extra rows belong to the virtual merchant, not the real source merchant
    extra["merchant_id"] = day["merchant_id"].iloc[0]
    extra["is_synthetic"] = 1
    extra["transaction_status"] = ACCEPTED
    # new customers: brand-new card tokens (same BIN mix as the merchant's history)
    extra["card_token"] = [f"syn{x:09x}" for x in rng.integers(0, 1 << 36, n_extra)]
    out = pd.concat([day, extra], ignore_index=True)
    n_c = int(round(len(out) * rng.uniform(0.18, 0.33)))
    acc = out.index[out["transaction_status"] == ACCEPTED]
    if n_c and len(acc):
        out.loc[rng.choice(acc, size=min(n_c, len(acc)), replace=False), "transaction_status"] = CANCELLED
    return out


def inj_channel_outage(day: pd.DataFrame, rng, channel: str, mode: str) -> pd.DataFrame:
    day = day.copy()
    on = day["payment_channel"] == channel
    if mode == "declined":  # gateway rejects most payments on that channel
        idx = day.index[on & (day["transaction_status"] == ACCEPTED)]
        k = int(round(len(idx) * rng.uniform(0.7, 0.95)))
        if k:
            day.loc[rng.choice(idx, size=k, replace=False), "transaction_status"] = DECLINED
        return day
    # mode == "down": channel completely unavailable
    return day[~on]


# --------------------------------------------------------------------------- #
def pick_window(dates: list, normal_mask: pd.Series, length: int, rng, used: set,
                lo: str | None = None, hi: str | None = None):
    """Random start date with >= MIN_HISTORY_DAYS before it, all days normal, not used,
    and the whole episode inside [lo, hi] (its train / cv / test window)."""
    cands = []
    for i in range(MIN_HISTORY_DAYS, len(dates) - length + 1):
        win = dates[i : i + length]
        if lo and win[0] < lo or hi and win[-1] > hi:
            continue
        if all(normal_mask.get(d, False) for d in win) and not (set(win) & used):
            cands.append(win)
    return cands[int(rng.integers(len(cands)))] if cands else None


def make_clone(tx_m: pd.DataFrame, lab_m: pd.DataFrame, new_id: str):
    t = tx_m.copy()
    t["merchant_id"] = new_id
    t["is_synthetic"] = 1
    lab = lab_m.copy()
    lab["merchant_id"] = new_id
    lab["is_synthetic"] = 1
    # a clone also inherits its source's REAL anomaly days (if any): keep them, but mark them
    lab["episode_id"] = np.where(lab["is_anomaly"] == 1, "REAL_COPY", "")
    return t, lab


def apply_episode(t, lab, win, fn, rng, ep_id, a_type, **kw):
    days = t["ts"].dt.strftime("%Y-%m-%d")
    keep = t[~days.isin(win)]
    parts = [keep]
    for d in win:
        day = t[days == d]
        parts.append(fn(day, rng, **kw) if kw else fn(day, rng))
    t = pd.concat(parts, ignore_index=True)
    m = lab["date"].isin(win)
    lab.loc[m, ["is_anomaly", "anomaly_type", "episode_id"]] = [1, a_type, ep_id]
    return t, lab


def main():
    ap = argparse.ArgumentParser()
    ap.add_argument("--tx", required=True)
    ap.add_argument("--labels", required=True)
    ap.add_argument("--out", default="augmented")
    ap.add_argument("--per-type", type=int, default=8, help="episodes per single-merchant type")
    ap.add_argument("--systemic-events", type=int, default=3, help="multi-merchant channel outages")
    ap.add_argument("--seed", type=int, default=42)
    ap.add_argument("--windows", help="name:start:end,... (pipeline/splits.py): episodes stay inside one window")
    a = ap.parse_args()
    rng = np.random.default_rng(a.seed)

    tx = pd.read_csv(a.tx)
    tx = tx.drop_duplicates().reset_index(drop=True)
    tx["ts"] = pd.to_datetime(tx["transaction_date"])
    tx["is_synthetic"] = 0
    lab = pd.read_csv(a.labels)
    lab["is_synthetic"] = 0
    lab["episode_id"] = np.where(lab["is_anomaly"] == 1, "REAL", "")

    dates = sorted(lab["date"].unique())
    merchants = sorted(lab["merchant_id"].unique())
    normal = {m: g.set_index("date")["is_anomaly"].eq(0) for m, g in lab.groupby("merchant_id")}
    tx_by_m = {m: g for m, g in tx.groupby("merchant_id")}
    lab_by_m = {m: g for m, g in lab.groupby("merchant_id")}

    syn_tx, syn_lab, log = [], [], []
    clone_no = 0

    # ---- single-merchant episodes -------------------------------------------------
    plans = {
        "DROP_VOLUME": (inj_drop, lambda: {"keep": rng.uniform(0.0, 0.6)}),
        "INTERRUPTION": (inj_interruption, lambda: {}),
        "SPIKE_DECLINED": (inj_declined, lambda: {"rate": rng.uniform(0.55, 0.8)}),
        "SPIKE_AMOUNT": (inj_amount, lambda: {"factor": rng.uniform(3.1, 4.7)}),
        "ATYPICAL_SURGE": (inj_surge, None),
        "PARTIAL_OUTAGE": (inj_partial_outage, lambda: {}),
    }
    # windows: "train:2026-09-01:2026-10-02,cv:...,test:..." -> every episode lies fully
    # inside ONE window, so nothing injected crosses from train into cv / test
    if a.windows:
        windows = [tuple(w.split(":")) for w in a.windows.split(",")]
    else:
        windows = [("all", dates[0], dates[-1])]
    channels = ["E-commerce (CIB / Edahabia)", "TPE / POS Terminal", "Mobile App", "Contactless / NFC"]

    for split, lo, hi in windows:
        tag = "" if split == "all" else f"{split[:2].upper()}-"

        # ---- single-merchant episodes ---------------------------------------------
        for a_type, (fn, params) in plans.items():
            for _ in range(a.per_type):
                m = merchants[int(rng.integers(len(merchants)))]
                L = int(rng.integers(EPISODE_LEN[a_type][0], EPISODE_LEN[a_type][1] + 1))
                win = pick_window(dates, normal[m], L, rng, set(), lo, hi)
                if win is None:
                    continue
                clone_no += 1
                cid = f"SYN-{tag}{m[4:]}-{clone_no:03d}"
                t, lb = make_clone(tx_by_m[m], lab_by_m[m], cid)
                # surge copies only VALID historical rows: a copied Declined row with an invalid
                # amount, re-labelled Accepted, would break the cleaning rule
                kw = params() if params else {"factor": rng.uniform(3.3, 4.4),
                                              "pool": tx_by_m[m][tx_by_m[m]["amount_valid"].astype(bool)]}
                ep = f"EP{clone_no:03d}"
                t, lb = apply_episode(t, lb, win, fn, rng, ep, a_type, **kw)
                syn_tx.append(t); syn_lab.append(lb)
                log.append({"episode_id": ep, "merchant_id": cid, "source": m, "type": a_type,
                            "split": split, "start": win[0], "end": win[-1], "days": L,
                            "param": {k: round(v, 3) for k, v in kw.items() if isinstance(v, float)}})

        # ---- multi-merchant systemic channel outages -------------------------------
        for e in range(a.systemic_events):
            ch = channels[int(rng.integers(len(channels)))]
            mode = "declined" if rng.random() < 0.5 else "down"
            L = int(rng.integers(1, 4))
            starts = [i for i in range(MIN_HISTORY_DAYS, len(dates) - L + 1)
                      if dates[i] >= lo and dates[i + L - 1] <= hi]
            if not starts:
                continue
            start_i = starts[int(rng.integers(len(starts)))]
            win = dates[start_i : start_i + L]
            users = [m for m in merchants
                     if (tx_by_m[m]["payment_channel"] == ch).mean() > 0.15
                     and all(normal[m].get(d, False) for d in win)]
            k = min(len(users), int(rng.integers(4, 9)))
            group = list(rng.choice(users, size=k, replace=False)) if k else []
            ev = f"SYS-{tag}{e+1:02d}"
            for m in group:
                clone_no += 1
                cid = f"SYN-{tag}{m[4:]}-{clone_no:03d}"
                t, lb = make_clone(tx_by_m[m], lab_by_m[m], cid)
                t, lb = apply_episode(t, lb, win, inj_channel_outage, rng, ev, "CHANNEL_OUTAGE",
                                      channel=ch, mode=mode)
                syn_tx.append(t); syn_lab.append(lb)
                log.append({"episode_id": ev, "merchant_id": cid, "source": m, "type": "CHANNEL_OUTAGE",
                            "split": split, "start": win[0], "end": win[-1], "days": L,
                            "param": {"channel": ch, "mode": mode}})

    out = Path(a.out); out.mkdir(parents=True, exist_ok=True)
    all_tx = pd.concat([tx] + syn_tx, ignore_index=True).sort_values(["ts", "merchant_id"])
    # recompute time helper columns (surge rows received new timestamps)
    all_tx["transaction_date"] = all_tx["ts"].dt.strftime("%Y-%m-%d %H:%M:%S")
    all_tx["date"] = all_tx["ts"].dt.strftime("%Y-%m-%d")
    all_tx["hour"] = all_tx["ts"].dt.hour
    all_tx["day_of_week"] = all_tx["ts"].dt.dayofweek
    all_tx["is_weekend"] = all_tx["day_of_week"].isin([4, 5])
    all_tx = all_tx.drop(columns="ts")
    # synthetic rows: refresh the outlier flag (amount spikes changed the amounts);
    # real rows keep the exact flags produced by the cleaning step
    syn = all_tx["is_synthetic"] == 1
    all_tx.loc[syn, "amount_outlier"] = flag_amount_outliers(all_tx[syn]).to_numpy()
    all_lab = pd.concat([lab] + syn_lab, ignore_index=True)
    all_tx.to_csv(out / "X_train_augmented.csv", index=False)
    all_lab.to_csv(out / "y_train_augmented.csv", index=False)
    pd.DataFrame(log).to_csv(out / "injection_log.csv", index=False)

    print(f"real tx {len(tx):,} -> augmented tx {len(all_tx):,}")
    print(f"merchants: {lab.merchant_id.nunique()} real + {clone_no} virtual")
    print(f"anomaly days: real {int(lab.is_anomaly.sum())} | synthetic "
          f"{int(all_lab.loc[all_lab.is_synthetic == 1, 'is_anomaly'].sum())}")
    print(pd.DataFrame(log).groupby(["split", "type"]).agg(episodes=("episode_id", "nunique"),
                                                        merchants=("merchant_id", "count"),
                                                        days=("days", "sum")))


if __name__ == "__main__":
    main()
