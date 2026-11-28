"""Clustering model for detected anomalies: which anomalies share a pattern, and could that be a coincidence?

Unit: one anomaly = one merchant's episode (consecutive flagged days of one merchant), so a 5-day stop counts once.

1. Describe each anomaly: problem family, type, failing channel (+ mode), merchant category, time window, size, money.
2. Distance between two anomalies (0 = same pattern, 1 = nothing in common): weighted mix of
     family (different problem)          w = 3.0
     type                                w = 1.0
     failing channel (when both have one) w = 2.0, 0.5 when only one of them has one (weak channel signals count)
     merchant category                   w = 1.5
     time gap between the two windows     w = 2.5, min(gap_days / TIME_SCALE_DAYS, 1)
     size of the problem (same family)    w = 0.5
   averaged over the components that apply (Gower-style distance for mixed categorical / numeric data).
3. Agglomerative clustering, average linkage, cut at DISTANCE_CUT: every pair inside a cluster is close ON AVERAGE.
4. For each cluster with >= MIN_MERCHANTS different merchants:
     shared patterns = attributes whose most common value covers >= SHARED_SHARE of the cluster's anomalies;
     coincidence test: among the N merchants exposed (channel users if the channel is shared, the category's
     merchants if the category is shared, else every active merchant), each merchant has the chance
     p = 1 - (1 - q)^W of showing this family of problem in the cluster's W days by itself (q = the period's rate of
     that family per merchant-day). chance = P(Binomial(N, p) >= k merchants). Kept as a shared cause when
     chance <= MAX_CHANCE and lift = (k / N) / p >= MIN_LIFT.
   Clusters that fail the test are dissolved: their anomalies stay single (merchant-specific).
Everything is deterministic (no random start), so the same detected anomalies always give the same clusters.
"""
from __future__ import annotations

from datetime import date

import numpy as np
import pandas as pd
from scipy.cluster.hierarchy import fcluster, linkage
from scipy.spatial.distance import squareform
from scipy.stats import binom

PARAMS = {
    "weights": {"family": 3.0, "type": 1.0, "channel": 2.0, "category": 1.5, "time": 2.5, "size": 0.5},
    "time_scale_days": 7,       # two anomalies a week or more apart are "far" in time
    "distance_cut": 0.30,       # average-linkage cut
    "min_merchants": 3,         # a shared pattern needs at least 3 different merchants (B1 / bank reporting rule)
    "shared_share": 0.8,        # an attribute is shared when its most common value covers >= 80% of the anomalies
    "max_chance": 1e-3,         # less than 1 chance in 1,000 to be a coincidence
    "min_lift": 2.0,            # at least twice the usual rate
    "channel_use_share": 0.05,  # a merchant uses a channel when it is >= 5% of its usual payments
}

CHANNELS = ("ecom", "pos", "app", "nfc")
FAMILY = {"INTERRUPTION": "low_activity", "DROP_VOLUME": "low_activity", "PARTIAL_OUTAGE": "low_activity",
          "CHANNEL_DROP": "low_activity", "SPIKE_DECLINED": "declines", "CHANNEL_DECLINED": "declines",
          "ATYPICAL_SURGE": "high_activity", "SPIKE_AMOUNT": "amounts", "AMOUNT_DROP": "amounts",
          "CANCELLATION_SPIKE": "reversals", "REFUND_SPIKE": "reversals", "UNUSUAL_HOURS": "hours"}
LOSS_FAMILIES = {"low_activity", "declines"}
LEVELS = ["CRITICAL", "HIGH", "MEDIUM", "LOW", ""]
WEEKDAYS = ["Monday", "Tuesday", "Wednesday", "Thursday", "Friday", "Saturday", "Sunday"]


# ---- 1. describe ---------------------------------------------------------------------------------------------------

def channel_failure(days: pd.DataFrame) -> pd.DataFrame:
    """failing_channel / failing_mode from the engine's channel signals, when the caller did not provide them
    (same rule as the platform: decline evidence >= 2 -> declines, else volume evidence >= 2 -> volume)."""
    out = days.copy()
    if "failing_channel" in out and "failing_mode" in out:
        return out
    dec = out.get("surprise_channel_declined_max", pd.Series(0.0, index=out.index)).fillna(0.0)
    low = out.get("surprise_channel_low_max", pd.Series(0.0, index=out.index)).fillna(0.0)
    empty = out.get("tx_count", pd.Series(1, index=out.index)).fillna(0).eq(0)
    conds = [empty, dec >= 2, low >= 2, dec >= 1, low >= 1]
    out["failing_mode"] = np.select(conds, ["silent", "declines", "volume", "declines_weak", "volume_weak"], default="")
    worst_dec = out.get("worst_channel_declined", pd.Series("", index=out.index)).astype(str)
    worst_low = out.get("worst_channel_low", pd.Series("", index=out.index)).astype(str)
    out["failing_channel"] = np.select(conds, ["all", worst_dec, worst_low, worst_dec, worst_low], default="")
    if "channels_used" not in out:
        shares = pd.DataFrame({c: out.get(f"ref_ch_{c}_share", pd.Series(0.0, index=out.index)).fillna(0.0)
                               for c in CHANNELS})
        out["channels_used"] = shares.apply(
            lambda r: ",".join(c for c in CHANNELS if r[c] >= PARAMS["channel_use_share"]), axis=1)
    return out


def _family(anomaly_type: str, mode: str, declined_rate=None, ref_declined_rate=None) -> str:
    """Problem family. A network channel failure seen at one merchant is classed by its channel signal (weak signals
    included), else by its own refusal rate (at least twice its usual rate -> declines)."""
    if anomaly_type == "CHANNEL_OUTAGE":
        mode = str(mode or "")
        if mode.startswith("declines"):
            return "declines"
        if mode.startswith("volume") or mode == "silent":
            return "low_activity"
        try:
            if float(declined_rate) >= 2 * float(ref_declined_rate) and float(declined_rate) > 0:
                return "declines"
        except (TypeError, ValueError):
            pass
        return "low_activity"
    return FAMILY.get(anomaly_type, "low_activity")


def _size(r: pd.Series, family: str) -> float:
    """Size of the problem, 0-1: share of payments missing, extra rejection rate, surge / amount ratio."""
    num = lambda k: float(r[k]) if k in r and pd.notna(r[k]) else np.nan  # noqa: E731
    if family == "low_activity":
        exp = num("expected_count")
        return float(np.clip(1 - num("tx_count") / exp, 0, 1)) if exp and exp > 0 else np.nan
    if family == "declines":
        return float(np.clip(num("declined_rate") - num("ref_declined_rate"), 0, 1))
    if family == "high_activity":
        exp = num("expected_count")
        return float(np.clip((num("tx_count") / exp - 1) / 3, 0, 1)) if exp and exp > 0 else np.nan
    if family == "amounts":
        ref = num("ref_amount_median")
        return float(np.clip(abs(np.log(num("amount_median") / ref)) / np.log(4), 0, 1)) if ref and ref > 0 else np.nan
    return np.nan


def describe(days: pd.DataFrame) -> pd.DataFrame:
    """One row per detected anomaly (merchant episode) with the attributes the distance uses."""
    d = channel_failure(days)
    f = d[d["is_anomaly"].astype(bool)].copy()
    if f.empty:
        return pd.DataFrame()
    f["date"] = f["date"].astype(str)
    ep = f.get("episode_id", pd.Series("", index=f.index)).fillna("").astype(str)
    f["_item"] = np.where(ep != "", f["merchant_id"].astype(str) + "|" + ep, f["merchant_id"].astype(str) + "|" + f["date"])
    rows = []
    for item, g in f.sort_values("date").groupby("_item", sort=False):
        score = g.get("anomaly_score", pd.Series(0.0, index=g.index)).fillna(0.0)
        peak = g.loc[score.idxmax()]
        raw_mode = str(peak.get("failing_mode", "") or "")
        mode = raw_mode.replace("_weak", "")            # a weak channel signal still points at that channel
        fam = _family(str(peak["anomaly_type"]), raw_mode, peak.get("declined_rate"), peak.get("ref_declined_rate"))
        ch = str(peak.get("failing_channel", "") or "")
        channel = ch if ch in CHANNELS and mode in ("declines", "volume") else ""
        impact = float(g.get("impact_dzd", pd.Series(0.0, index=g.index)).fillna(0.0).sum())
        crit = [c for c in g.get("criticality", pd.Series("", index=g.index)).fillna("").astype(str)]
        rows.append({"item": item, "merchant_id": str(peak["merchant_id"]), "category": str(peak.get("category", "")),
                     "type": str(peak["anomaly_type"]), "subtype": str(peak.get("anomaly_subtype", "") or ""),
                     "family": fam, "channel": channel, "mode": mode if channel else "",
                     "start": g["date"].min(), "end": g["date"].max(), "dates": sorted(g["date"].unique()),
                     "n_days": int(g["date"].nunique()), "size": _size(peak, fam),
                     "payments_at_risk": impact if fam in LOSS_FAMILIES else 0.0,
                     "unusual_value": 0.0 if fam in LOSS_FAMILIES else impact,
                     "criticality": min(crit, key=lambda c: LEVELS.index(c) if c in LEVELS else 9) if crit else "",
                     "explanation": str(peak.get("explanation", "") or ""), "peak_date": str(peak["date"]),
                     "declined_rate": peak.get("declined_rate"), "ref_declined_rate": peak.get("ref_declined_rate"),
                     "tx_count": peak.get("tx_count"), "expected_count": peak.get("expected_count")})
    return pd.DataFrame(rows).sort_values(["start", "merchant_id"]).reset_index(drop=True)


# ---- 2. distance ---------------------------------------------------------------------------------------------------

def _gap(a_start: str, a_end: str, b_start: str, b_end: str) -> int:
    a0, a1, b0, b1 = (date.fromisoformat(x) for x in (a_start, a_end, b_start, b_end))
    return max(0, (b0 - a1).days, (a0 - b1).days)


def distance_matrix(items: pd.DataFrame, params: dict = PARAMS) -> np.ndarray:
    w = params["weights"]
    n = len(items)
    D = np.zeros((n, n))
    r = items.to_dict("records")
    for i in range(n):
        for j in range(i + 1, n):
            a, b = r[i], r[j]
            num = den = 0.0
            for key in ("family", "type", "category"):
                num += w[key] * (a[key] != b[key])
                den += w[key]
            if a["channel"] or b["channel"]:
                num += w["channel"] * (0.0 if a["channel"] == b["channel"] else 0.5 if not (a["channel"] and b["channel"]) else 1.0)
                den += w["channel"]
            gap = _gap(a["start"], a["end"], b["start"], b["end"])
            num += w["time"] * min(gap / params["time_scale_days"], 1.0)
            den += w["time"]
            if a["family"] == b["family"] and pd.notna(a["size"]) and pd.notna(b["size"]):
                num += w["size"] * abs(a["size"] - b["size"])
                den += w["size"]
            D[i, j] = D[j, i] = num / den
    return D


# ---- 3-4. cluster, shared patterns, coincidence test ---------------------------------------------------------------

def _shared(members: pd.DataFrame, params: dict) -> list[dict]:
    """Attributes whose most common value covers >= shared_share of the cluster."""
    out = []
    n = len(members)
    attrs = {"family": members["family"], "type": members["type"], "channel": members["channel"].where(members["channel"] != ""),
             "category": members["category"],
             "day": members["start"].where(members["start"] == members["end"]),
             "weekday": members["start"].map(lambda s: WEEKDAYS[date.fromisoformat(s).weekday()])}
    for name, col in attrs.items():
        col = col.dropna()
        if col.empty:
            continue
        value, count = col.value_counts().index[0], int(col.value_counts().iloc[0])
        if count / n >= params["shared_share"]:
            out.append({"feature": name, "value": value, "share": round(count / n, 3), "count": count})
    return out


def _exposed(days: pd.DataFrame, start: str, end: str, shared: dict) -> pd.Series:
    """Merchants exposed to the pattern in the window: active then, and channel users / category members if shared."""
    win = days[(days["date"].astype(str) >= start) & (days["date"].astype(str) <= end)]
    if "channel" in shared and "channels_used" in win:
        win = win[win["channels_used"].fillna("").str.split(",").apply(lambda s: shared["channel"] in s)]
    if "category" in shared:
        win = win[win["category"] == shared["category"]]
    return win["merchant_id"].drop_duplicates()


class AnomalyClusterer:
    """fit_predict(days) on the merchant-days of a period (normal days included: they give the base rates)."""

    def __init__(self, params: dict | None = None):
        self.params = {**PARAMS, **(params or {})}

    def fit_predict(self, days: pd.DataFrame) -> dict:
        p = self.params
        if "category" not in days and "merchant_category" in days:   # the engine's own column name
            days = days.rename(columns={"merchant_category": "category"})
        days = channel_failure(days)
        days = days.assign(date=days["date"].astype(str))
        items = describe(days)
        summary = {"anomalies": len(items), "merchant_days": int(len(days)),
                   "anomalous_merchant_days": int(days["is_anomaly"].astype(bool).sum()), "clustered": 0,
                   "single": len(items), "clusters": 0, "params": {k: v for k, v in p.items()}}
        if len(items) < p["min_merchants"]:
            return {"clusters": [], "summary": summary, "items": items}
        D = distance_matrix(items, p)
        labels = fcluster(linkage(squareform(D, checks=False), method="average"), t=p["distance_cut"], criterion="distance")
        items = items.assign(cluster=labels)

        flagged = days[days["is_anomaly"].astype(bool)].copy()
        modes = flagged.get("failing_mode", pd.Series("", index=flagged.index)).fillna("")
        flagged["family"] = [_family(str(t), str(m), dr, rr) for t, m, dr, rr in zip(
            flagged["anomaly_type"], modes, flagged.get("declined_rate", pd.Series(np.nan, index=flagged.index)),
            flagged.get("ref_declined_rate", pd.Series(np.nan, index=flagged.index)))]
        family_rate = flagged.groupby("family").size() / max(len(days), 1)

        clusters = []
        for lab, m in items.groupby("cluster"):
            k = m["merchant_id"].nunique()
            if k < p["min_merchants"]:
                continue
            shared = _shared(m, p)
            sh = {s["feature"]: s["value"] for s in shared}
            family = sh.get("family", m["family"].mode().iloc[0])
            start, end = m["start"].min(), m["end"].max()
            window = (date.fromisoformat(end) - date.fromisoformat(start)).days + 1
            exposed = _exposed(days, start, end, sh)
            n_exp = max(int(exposed.nunique()), k)
            q = float(family_rate.get(family, 0.0)) or 1e-4
            p_merchant = 1 - (1 - q) ** window
            chance = float(binom.sf(k - 1, n_exp, p_merchant))
            lift = (k / n_exp) / p_merchant if p_merchant > 0 else float("inf")
            if chance > p["max_chance"] or lift < p["min_lift"]:
                continue
            sub = D[np.ix_(m.index, m.index)]
            cohesion = float(1 - sub[np.triu_indices(len(m), 1)].mean()) if len(m) > 1 else 1.0
            clusters.append(self._describe_cluster(m, shared, family, start, end, window, k, n_exp, q, p_merchant,
                                                   chance, lift, cohesion))
        clusters.sort(key=lambda c: (LEVELS.index(c["criticality"]) if c["criticality"] in LEVELS else 9,
                                     -c["payments_at_risk"], -c["n_merchants"], c["start"]))
        seen: dict[str, int] = {}
        for rank, c in enumerate(clusters, 1):
            c["rank"] = rank
            seen[c["id"]] = seen.get(c["id"], 0) + 1
            if seen[c["id"]] > 1:
                c["id"] = f"{c['id']}-{seen[c['id']]}"
        clustered = {i for c in clusters for i in c["items"]}
        items["cluster_id"] = items["item"].map({i: c["id"] for c in clusters for i in c["items"]}).fillna("")
        summary.update(clustered=len(clustered), single=len(items) - len(clustered), clusters=len(clusters))
        return {"clusters": clusters, "summary": summary, "items": items}

    @staticmethod
    def _describe_cluster(m, shared, family, start, end, window, k, n_exp, q, p_merchant, chance, lift, cohesion) -> dict:
        sh = {s["feature"]: s["value"] for s in shared}
        anchor = sh.get("channel") or (sh.get("category", "").split(" ")[0] if "category" in sh else "") or "net"
        cid = f"CL-{start.replace('-', '')}-{family}-{anchor}".replace("&", "and")
        merchants = []
        for mid, g in m.groupby("merchant_id"):
            merchants.append({"merchant_id": mid, "category": g["category"].iloc[0],
                              "dates": sorted({d for ds in g["dates"] for d in ds}), "types": sorted(set(g["type"])),
                              "channel": next((c for c in g["channel"] if c), ""),
                              "payments_at_risk": round(float(g["payments_at_risk"].sum())),
                              "unusual_value": round(float(g["unusual_value"].sum())),
                              "criticality": min(g["criticality"], key=lambda c: LEVELS.index(c) if c in LEVELS else 9),
                              "explanation": g.sort_values("start")["explanation"].iloc[0]})
        merchants.sort(key=lambda x: (-x["payments_at_risk"], -x["unusual_value"], x["merchant_id"]))
        dec = m[["declined_rate", "ref_declined_rate"]].apply(pd.to_numeric, errors="coerce")
        low = m[["tx_count", "expected_count"]].apply(pd.to_numeric, errors="coerce")
        modes = m["mode"][m["mode"] != ""]
        return {
            "id": cid, "family": family, "shared": shared, "start": start, "end": end, "window_days": window,
            "dates": sorted({d for ds in m["dates"] for d in ds}), "items": list(m["item"]),
            "n_anomalies": len(m), "n_merchants": k, "n_merchant_days": int(m["n_days"].sum()),
            "types": m["type"].value_counts().to_dict(), "categories": m["category"].value_counts().to_dict(),
            "channel": sh.get("channel", ""), "mode": modes.mode().iloc[0] if len(modes) else "",
            "payments_at_risk": round(float(m["payments_at_risk"].sum())),
            "unusual_value": round(float(m["unusual_value"].sum())),
            "criticality": min(m["criticality"], key=lambda c: LEVELS.index(c) if c in LEVELS else 9),
            "longest_days": int(m["n_days"].max()),
            "metrics": {"declined_rate": _mean(dec["declined_rate"]), "usual_declined_rate": _mean(dec["ref_declined_rate"]),
                        "payments": _mean(low["tx_count"]), "usual_payments": _mean(low["expected_count"]),
                        "mean_size": _mean(m["size"])},
            "test": {"exposed_merchants": n_exp, "affected_merchants": k, "family_rate_per_day": round(q, 5),
                     "chance_per_merchant": round(p_merchant, 5), "chance": chance, "lift": round(lift, 1),
                     "cohesion": round(cohesion, 3)},
            "merchants": merchants,
        }


def _mean(s: pd.Series):
    s = pd.to_numeric(s, errors="coerce").dropna()
    return round(float(s.mean()), 4) if len(s) else None


def cluster_anomalies(days: pd.DataFrame, params: dict | None = None) -> dict:
    """Cluster the detected anomalies of `days` (all merchant-days of the period). Returns clusters + summary;
    `items` (one row per detected anomaly, with its cluster_id or '') is included for the caller."""
    return AnomalyClusterer(params).fit_predict(days)
