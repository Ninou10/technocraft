"""Priority score (0-100) and criticality level, computed AFTER detection. Request: docs/business/PRIORITY_SCORE_REQUEST.md

Detection (models/ensemble.py) decides `is_anomaly` and the submitted `anomaly_score`. This module runs on its output,
never writes those columns and is never read by the detection, so the score cannot change which days are flagged
(tests/run_checks.py, checks 5a-5e). It replaces the hand-set severity of statistical.add_severity (D-38 / D-44):
`severity_score`, `criticality`, `incident_severity` and `incident_criticality` are recomputed here.

1. Parameters: the inputs of the repo's severity (statistical.severity_parts), defined on EVERY merchant-day (normal
   days too, needed to learn t1), from today and the past only:
     p_strength       log(1 + e), e = -log10 probability of the strongest signal (4 = a 1-in-10,000 day)
     p_size           size of the problem, 0-1 (share of payments lost, extra decline rate, surge ratio, ...)
     p_money          log10(1 + money involved, DZD)
     p_duration       log(1 + consecutive abnormal days, today included)
     p_recurrence     earlier abnormal stretches of this merchant in the last 7 days (0, 1, 2+)
     p_merchant_size  the merchant's usual daily value / the median merchant's (0-3)
     p_spread         log(1 + merchants with the same channel problem that day)
   Not used: "ongoing" (depends on where the data file ends, not on the anomaly).
2. Per anomaly type, x = b + w . z (z = standardised parameters). Weights w >= 0 learned from the labels
   (is_anomaly of the train split, injected anomalies included) by a class-balanced logistic regression.
3. Per type, thresholds t1 < t2 < t3 < t4 on x:
     t1           learned from the labels: the best anomaly / normal cut (best F1 on the CV split)
     t2, t3, t4   quantiles of the type's labelled anomalies above t1; the quantiles depend on how serious the type is
                  (BASE_SEVERITY): a HIGH type reaches HIGH / CRITICAL sooner than a LOW type.
   A type with too few labelled anomalies uses the model fitted on all types together (with its own quantiles).
4. f: x -> 0-100, strictly increasing and smooth, f(t1)=20, f(t2)=40, f(t3)=60, f(t4)=80. Between thresholds a
   monotone cubic Hermite curve (Fritsch-Butland slopes), so [t_k, t_k+1] maps into its band; above t4
   80 + 20 (1 - e^-(...)) approaches 100 without reaching it; below t1 20 e^(...).
5. Flagged day: max(20, f(x)), and 100 directly for the always-critical cases: an accepted contactless / NFC payment
   above the cap (models/rules.py CONTACTLESS_CAP, 2,500 DZD), and the CHANNEL_OUTAGE network incident (the
   incident scores 100; each member merchant keeps its own score unless OUTAGE_MEMBERS_ALWAYS_100).
   Normal day: min(f(x), 19.9): the detector decided "not an anomaly", the score only says how close it came.
   Food rule (models/rules.py FOOD_AMOUNT_LIMIT): an accepted Food & Dining payment above 25,000 DZD scores
   food_limit_score(amount): the same kind of curve on x = log2(amount / 25,000), thresholds at x1 / x3 / x9 / x27 the
   limit (25k / 75k / 225k / 675k DZD) -> 20 / 40 / 60 / 80: a ratio, and CRITICAL only for an absurd food amount
   (the largest food payment in the data is 26,593 DZD). Not learned, nothing fitted.
   A flagged day keeps the higher of its learned score and its food score.
   Rule anomalies (rule_anomalies): contactless and food hits on days the detector did NOT flag become their own
   merchant-day items in the priority queue (CONTACTLESS_OVER_LIMIT = 100, FOOD_AMOUNT_OVER_LIMIT = food score).
   They are shown and ranked, never written to the submission.
6. Levels: [20, 40) LOW, [40, 60) MEDIUM, [60, 80) HIGH, [80, 100] CRITICAL; below 20: none.
7. One priority queue (PriorityQueue, rank_items) orders every anomaly of every type on this score.
"""
from __future__ import annotations

import heapq
import itertools

import numpy as np
import pandas as pd
from scipy.optimize import minimize
from scipy.special import expit

from models.catalog import add_catalog
from models.rules import RULES
from models.statistical import BASE_SEVERITY, SIGNALS, T_LOW, impact_for, problem_size

PARAMETERS = ["p_strength", "p_size", "p_money", "p_duration", "p_recurrence", "p_merchant_size", "p_spread"]
PARAMETER_LABEL = {"p_strength": "how unusual the day is", "p_size": "size of the problem",
                   "p_money": "money involved", "p_duration": "duration", "p_recurrence": "came back recently",
                   "p_merchant_size": "merchant size", "p_spread": "merchants affected"}
LEVELS = ["LOW", "MEDIUM", "HIGH", "CRITICAL"]
KNOT_SCORES = np.array([20.0, 40.0, 60.0, 80.0])
FLOOR = 20.0
CAP = 99.9                        # 100 is kept for the always-critical cases
NORMAL_CAP = 19.9                 # a day the detector did not flag stays below the anomaly line
ALWAYS_CRITICAL_TYPES = {"CHANNEL_OUTAGE"}
# The network incident (one channel failing at >= 3 merchants) always scores 100. Each member merchant keeps its own
# learned score (B1 4.5 / D-38: the 5 Nov incident has 29 members with 2-3 failed payments each). True = every
# member day scores 100 too.
OUTAGE_MEMBERS_ALWAYS_100 = False
CONTACTLESS_CAP_DZD = float(RULES["CONTACTLESS_CAP"]["cap_dzd"])
FOOD_CATEGORY = RULES["FOOD_AMOUNT_LIMIT"]["category"]
FOOD_LIMIT_DZD = float(RULES["FOOD_AMOUNT_LIMIT"]["limit_dzd"])
FOOD_STEPS = np.log2([1.0, 3.0, 9.0, 27.0])  # x1, x3, x9, x27 the limit (25k, 75k, 225k, 675k DZD) -> 20, 40, 60, 80
RULE_TYPES = {"CONTACTLESS_CAP": "CONTACTLESS_OVER_LIMIT", "FOOD_AMOUNT_LIMIT": "FOOD_AMOUNT_OVER_LIMIT"}
# share of a type's labelled anomalies (above t1) below t2 / t3 / t4, by how serious the type is
LEVEL_QUANTILES = {"HIGH": (0.10, 0.30, 0.70), "MEDIUM": (0.30, 0.65, 0.90), "LOW": (0.60, 0.90, 0.98)}
MIN_TRAIN_POSITIVES = 15          # per-type model only with at least this many labelled anomalies in train ...
MIN_CV_POSITIVES = 5              # ... and this many in CV (where t1 is chosen); otherwise the all-types model
MIN_NEGATIVES = 20                # ... and normal days to separate them from (train and CV each)
MIN_ABOVE_T1 = 10                 # labelled anomalies above t1 needed for the t2-t4 quantiles
MIN_BAND = 0.2                    # each level spans at least 0.2 x the spread (std) of the type's anomaly scores
STRENGTH_CAP = 100.0
DURATION_CAP = 14
RECURRENCE_DAYS = 7
L2 = 0.01
POOLED = "_ALL_TYPES_"


# ---- parameters ---------------------------------------------------------------------------------------------------

def candidate_type(df: pd.DataFrame) -> pd.Series:
    """The anomaly type of each row (for a flagged day it is exactly `anomaly_type`, see statistical.finalize)."""
    return df["top_signal"].map(SIGNALS).fillna("DROP_VOLUME")


def add_parameters(df: pd.DataFrame) -> pd.DataFrame:
    """Add the parameters p_* to every row of a detection output (signals, evidence, top_signal ...)."""
    out = df.copy()
    t = candidate_type(out)
    out["p_strength"] = np.log1p(out["evidence"].fillna(0).clip(0, STRENGTH_CAP))
    out["p_size"] = problem_size(out, t).fillna(0).to_numpy()
    money = np.clip(np.nan_to_num(impact_for(out, t), nan=0.0), 0, None)          # no reference -> 0
    out["p_money_dzd"] = np.round(money, 0)
    out["p_money"] = np.log10(1 + money)
    usual = (out["ref_amount_median"] * out["expected_count"]).fillna(0)
    ratio = usual / usual.groupby(out["date"]).transform("median").replace(0, np.nan)
    out["p_merchant_size"] = ratio.fillna(1).clip(0, 3)
    spread = out["network_merchants"] if "network_merchants" in out else pd.Series(0, index=out.index)
    out["p_spread"] = np.log1p(spread.fillna(0).clip(lower=0))

    order = out.sort_values(["merchant_id", "date"]).index      # one row per merchant per calendar day (grid)
    d = out.loc[order]
    m = d["merchant_id"]
    active = d["evidence"].fillna(0) >= T_LOW
    run_id = (active != active.groupby(m).shift()).cumsum()
    run = active.astype(int).groupby([m, run_id]).cumsum()
    starts = (active & ~active.groupby(m).shift(fill_value=False).astype(bool)).astype(int)
    recent = starts.groupby(m).transform(lambda s: s.rolling(RECURRENCE_DAYS, min_periods=1).sum())
    out.loc[order, "p_duration_days"] = run.to_numpy()
    current_in_window = (active & (run <= RECURRENCE_DAYS)).astype(int)   # today's own stretch is not a "return"
    out.loc[order, "p_recurrence"] = (recent - current_in_window).clip(0, 2).to_numpy()
    out["p_duration"] = np.log1p(out["p_duration_days"].clip(upper=DURATION_CAP))
    return out


# ---- learning ------------------------------------------------------------------------------------------------------

def fit_nonnegative_logit(Z: np.ndarray, y: np.ndarray, l2: float = L2) -> tuple[float, np.ndarray]:
    """Class-balanced L2 logistic regression with weights >= 0 (intercept free). Returns (b, w)."""
    y = np.asarray(y).astype(int)
    n, k = Z.shape
    pos, neg = max(int(y.sum()), 1), max(int(n - y.sum()), 1)
    sw = np.where(y == 1, n / (2 * pos), n / (2 * neg))
    s = 2 * y - 1

    def loss(theta):
        b, w = theta[0], theta[1:]
        margin = s * (b + Z @ w)
        g = -s * expit(-margin) * sw
        value = (sw * np.logaddexp(0, -margin)).sum() / n + l2 * (w @ w) / 2
        return value, np.r_[g.sum() / n, Z.T @ g / n + l2 * w]

    res = minimize(loss, np.zeros(k + 1), jac=True, method="L-BFGS-B", bounds=[(None, None)] + [(0, None)] * k)
    b, w = float(res.x[0]), np.asarray(res.x[1:])
    if w.sum() <= 1e-9:            # nothing learned: fall back to the evidence alone
        w = np.eye(k)[0]
    return b, w


def best_f1_threshold(x: np.ndarray, y: np.ndarray) -> tuple[float, float]:
    """Threshold t (anomaly when x >= t) with the best F1 on (x, y). Returns (t, F1)."""
    y = np.asarray(y).astype(int)
    if y.sum() == 0:
        return float(np.max(x)), 0.0
    order = np.argsort(-x, kind="stable")
    xs, ys = x[order], y[order]
    tp, fp = np.cumsum(ys), np.cumsum(1 - ys)
    last = np.r_[xs[1:] != xs[:-1], True]          # only cut between different values
    f1 = np.where(last, 2 * tp / (2 * tp + fp + (y.sum() - tp)), -1)
    i = int(np.argmax(f1))
    return float(xs[i]), float(f1[i])


def increasing(t: list[float], gap: float) -> np.ndarray:
    t = np.asarray(t, dtype=float)
    for i in range(1, len(t)):
        t[i] = max(t[i], t[i - 1] + gap)
    return t


# ---- the 0-100 map ---------------------------------------------------------------------------------------------------

class ScoreMap:
    """Strictly increasing, continuously differentiable f with f(t_k) = 20, 40, 60, 80 and values in (0, 100).

    Inside [t1, t4]: cubic Hermite interpolation with Fritsch-Butland slopes (harmonic mean of the neighbouring
    secants; the secant itself at t1 and t4). They satisfy the Fritsch-Carlson monotonicity condition (slope / secant
    <= 2 at both ends of every interval), so f never decreases and [t_k, t_k+1] maps into [f(t_k), f(t_k+1)].
    Outside: exponential tails with the same slope at the joint.
    """

    def __init__(self, t: np.ndarray):
        self.t = np.asarray(t, dtype=float)
        self.y = KNOT_SCORES.copy()
        sec = np.diff(self.y) / np.diff(self.t)
        d = np.empty(4)
        d[0], d[3] = sec[0], sec[2]
        d[1:3] = 2 * sec[:-1] * sec[1:] / (sec[:-1] + sec[1:])
        self.d = d

    def __call__(self, x) -> np.ndarray:
        x = np.asarray(x, dtype=float)
        t, y, d = self.t, self.y, self.d
        out = np.empty_like(x)
        lo, hi = x < t[0], x > t[3]
        out[lo] = y[0] * np.exp(d[0] * (x[lo] - t[0]) / y[0])
        out[hi] = 100 - (100 - y[3]) * np.exp(-d[3] * (x[hi] - t[3]) / (100 - y[3]))
        mid = ~(lo | hi)
        k = np.clip(np.searchsorted(t, x[mid], side="right") - 1, 0, 2)
        h = t[k + 1] - t[k]
        s = (x[mid] - t[k]) / h
        out[mid] = ((2 * s**3 - 3 * s**2 + 1) * y[k] + (s**3 - 2 * s**2 + s) * h * d[k]
                    + (-2 * s**3 + 3 * s**2) * y[k + 1] + (s**3 - s**2) * h * d[k + 1])
        return out


def food_limit_score(amount) -> np.ndarray:
    """Food payment above the limit -> 20 (at the limit) ... 80 (27x the limit) ... -> 100; 0 at or below the limit."""
    a = np.asarray(amount, dtype=float)
    over = np.nan_to_num(a, nan=0.0) > FOOD_LIMIT_DZD
    s = ScoreMap(FOOD_STEPS)(np.log2(np.where(over, a, FOOD_LIMIT_DZD) / FOOD_LIMIT_DZD))
    return np.where(over, np.round(np.clip(s, FLOOR, CAP), 1), 0.0)


def level_of(score) -> np.ndarray:
    """[20, 40) LOW, [40, 60) MEDIUM, [60, 80) HIGH, [80, 100] CRITICAL; below 20 (not an anomaly): ''."""
    s = np.asarray(score, dtype=float)
    return np.select([s >= 80, s >= 60, s >= 40, s >= 20], LEVELS[::-1], default="")


# ---- the scorer ------------------------------------------------------------------------------------------------------

class PriorityScorer:
    """Fitted per-type weights, thresholds t1-t4 and maps. `apply` scores a detection output."""

    def __init__(self):
        self.mean = self.std = None
        self.models: dict[str, dict] = {}
        self.thresholds: dict[str, np.ndarray] = {}
        self.report: dict = {}

    def _z(self, df: pd.DataFrame) -> np.ndarray:
        return (df[PARAMETERS].to_numpy(dtype=float) - self.mean) / self.std

    def model_for(self, a_type: str) -> dict:
        return self.models.get(a_type) or self.models[POOLED]

    def raw(self, df: pd.DataFrame, types: pd.Series) -> np.ndarray:
        Z, x = self._z(df), np.zeros(len(df))
        for t in pd.unique(types):
            m = (types == t).to_numpy()
            mod = self.model_for(t)
            x[m] = mod["b"] + Z[m] @ mod["w"]
        return x

    def fit(self, rows: pd.DataFrame) -> "PriorityScorer":
        """rows: labelled merchant-days with the p_* parameters, `split` (train / cv / test) and is_anomaly_true.
        Weights: train rows. t1: CV rows. Quantiles: train + CV anomalies. Test rows are never read.
        """
        rows = rows if set(PARAMETERS) <= set(rows.columns) else add_parameters(rows)
        rows = rows[rows["split"].isin(["train", "cv"])].reset_index(drop=True)
        rows = rows.assign(_type=candidate_type(rows), _y=rows["is_anomaly_true"].fillna(0).astype(int))
        X = rows.loc[rows["split"] == "train", PARAMETERS].to_numpy(dtype=float)
        self.mean = X.mean(axis=0)
        self.std = np.where(X.std(axis=0) > 0, X.std(axis=0), 1.0)

        groups = {POOLED: rows}
        for t, g in rows.groupby("_type"):
            tr_y, cv_y = g.loc[g["split"] == "train", "_y"], g.loc[g["split"] == "cv", "_y"]
            if (tr_y.sum() >= MIN_TRAIN_POSITIVES and cv_y.sum() >= MIN_CV_POSITIVES
                    and (tr_y == 0).sum() >= MIN_NEGATIVES and (cv_y == 0).sum() >= MIN_NEGATIVES):
                groups[t] = g
        for name, g in groups.items():
            tr, cv = g[g["split"] == "train"], g[g["split"] == "cv"]
            b, w = fit_nonnegative_logit(self._z(tr), tr["_y"].to_numpy())
            t1, f1 = best_f1_threshold(b + self._z(cv) @ w, cv["_y"].to_numpy())
            x_pos = b + self._z(g[g["_y"] == 1]) @ w
            self.models[name] = {"b": b, "w": w, "t1": t1, "cv_f1_at_t1": f1, "x_pos": np.sort(x_pos),
                                 "n_train_pos": int(tr["_y"].sum()), "n_cv_pos": int(cv["_y"].sum())}
        for t in sorted(set(BASE_SEVERITY) | set(SIGNALS.values())):
            self.thresholds[t] = self._thresholds_for(t)
        self.maps = {t: ScoreMap(th) for t, th in self.thresholds.items()}
        self.report = self._report()
        return self

    def _thresholds_for(self, a_type: str) -> np.ndarray:
        mod = self.model_for(a_type)
        t1, above = mod["t1"], mod["x_pos"][mod["x_pos"] >= mod["t1"]]
        if len(above) < MIN_ABOVE_T1:
            pooled = self.models[POOLED]["x_pos"]
            above = pooled[pooled >= t1]
        spread = float(np.std(mod["x_pos"])) or 1.0
        q = LEVEL_QUANTILES[BASE_SEVERITY.get(a_type, "LOW")]
        t = [t1] + ([float(np.quantile(above, p)) for p in q] if len(above) else [t1 + spread * (i + 1) for i in range(3)])
        return increasing(t, gap=MIN_BAND * spread)  # bunched quantiles would leave a level almost empty

    def _report(self) -> dict:
        return {"parameters": PARAMETERS,
                "standardisation": {"mean": self.mean.round(4).tolist(), "std": self.std.round(4).tolist()},
                "always_100": {"types": sorted(ALWAYS_CRITICAL_TYPES), "contactless_cap_dzd": CONTACTLESS_CAP_DZD},
                "level_quantiles": LEVEL_QUANTILES,
                "models": {k: {"weights": dict(zip(PARAMETERS, np.round(v["w"], 4).tolist())),
                               "intercept": round(v["b"], 4), "t1": round(v["t1"], 4),
                               "cv_f1_at_t1": round(v["cv_f1_at_t1"], 4),
                               "train_anomalies": v["n_train_pos"], "cv_anomalies": v["n_cv_pos"]}
                           for k, v in self.models.items()},
                "types": {t: {"model": t if t in self.models else POOLED, "base_level": BASE_SEVERITY.get(t, "LOW"),
                              "thresholds": np.round(th, 4).tolist(), "always_100": t in ALWAYS_CRITICAL_TYPES}
                          for t, th in self.thresholds.items()}}

    def apply(self, pred: pd.DataFrame) -> pd.DataFrame:
        """Detection output -> severity_score (0-100), criticality, incident_severity / incident_criticality,
        priority_reason, priority_drivers. `is_anomaly`, `anomaly_score` and every detection column are left as they are.
        """
        out = pred.copy() if set(PARAMETERS) <= set(pred.columns) else add_parameters(pred)
        flagged = out["is_anomaly"].eq(1).to_numpy()
        named = out.get("anomaly_type", pd.Series("", index=out.index)).fillna("")
        types = named.where(flagged & ~named.isin(["", "NORMAL"]), candidate_type(out))
        x = self.raw(out, types)
        f = np.zeros(len(out))
        for t in pd.unique(types):
            m = (types == t).to_numpy()
            f[m] = self.maps.get(t, self.maps["DROP_VOLUME"])(x[m])
        cap = out["nfc_accepted_max"].fillna(0).to_numpy() > CONTACTLESS_CAP_DZD if "nfc_accepted_max" in out \
            else np.zeros(len(out), dtype=bool)
        outage = flagged & types.isin(ALWAYS_CRITICAL_TYPES).to_numpy()
        member_100 = outage if OUTAGE_MEMBERS_ALWAYS_100 else np.zeros(len(out), dtype=bool)
        score = np.where(flagged, np.clip(np.maximum(FLOOR, f), FLOOR, CAP), np.minimum(f, NORMAL_CAP))
        food = np.zeros(len(out))
        if "amount_accepted_max" in out and "merchant_category" in out:
            food = np.where(out["merchant_category"].eq(FOOD_CATEGORY), food_limit_score(out["amount_accepted_max"]), 0.0)
        food_up = flagged & (food > score)
        score = np.where(food_up, food, score)
        score = np.round(np.where(flagged & (member_100 | cap), 100.0, score), 1)
        reason = np.select([member_100, flagged & cap, food_up, outage, flagged & (f < FLOOR), flagged],
                           ["channel_outage", "contactless_cap", "food_limit", "network_member", "floor", "learned"], "")

        W = np.zeros((len(out), len(PARAMETERS)))     # main drivers: the two parameters pushing the score up most
        for t in pd.unique(types):
            W[(types == t).to_numpy()] = self.model_for(t)["w"]
        contrib = self._z(out) * W
        top = np.argsort(-contrib, axis=1)[:, :2]
        names = np.array(PARAMETERS)
        drivers = [",".join(names[k][c[k] > 0]) if fl else "" for k, c, fl in zip(top, contrib, flagged)]

        out["priority_raw"] = np.round(x, 4)
        out["severity_score"] = score
        out["criticality"] = level_of(score)
        out["priority_reason"] = reason
        out["priority_drivers"] = drivers
        if "incident_id" in out:   # an incident's priority = its most urgent member; a network incident = 100
            inc = out["incident_id"].fillna("").where(flagged, "")
            best = pd.Series(score, index=out.index).where(flagged).groupby(inc).transform("max")
            network = pd.Series(outage, index=out.index).groupby(inc).transform("max").astype(bool)
            out["incident_severity"] = np.where(flagged, np.where(network, 100.0, best), 0.0)
            out["incident_criticality"] = np.where(flagged, level_of(out["incident_severity"]), "")
        return add_catalog(out)   # the ID / name of each anomaly in the team's list (display only)


def rule_anomalies(alerts: pd.DataFrame, pred: pd.DataFrame | None = None) -> pd.DataFrame:
    """Contactless-cap and food-limit hits (models/rules.py rule_alerts) -> merchant-day anomalies for the priority
    queue: CONTACTLESS_OVER_LIMIT scores 100 (CRITICAL), FOOD_AMOUNT_OVER_LIMIT scores food_limit_score(largest amount).
    A hit on a day the detector already flagged is not repeated: that day's own score already includes it (apply).
    """
    cols = ["merchant_id", "date", "anomaly_type", "rule", "severity_score", "criticality", "n", "max_amount",
            "over_amount", "detail"]
    a = alerts[alerts["rule"].isin(list(RULE_TYPES))].copy()
    if pred is not None and len(a):
        flagged = pred.loc[pred["is_anomaly"].eq(1), ["merchant_id", "date"]].astype(str).apply(tuple, axis=1)
        a = a[~a[["merchant_id", "date"]].astype(str).apply(tuple, axis=1).isin(set(flagged))]
    if a.empty:
        return pd.DataFrame(columns=cols)
    a["anomaly_type"] = a["rule"].map(RULE_TYPES)
    a["severity_score"] = np.where(a["rule"].eq("CONTACTLESS_CAP"), 100.0, food_limit_score(a["max_amount"]))
    a["criticality"] = level_of(a["severity_score"])
    return a[cols].reset_index(drop=True)


# ---- priority queue --------------------------------------------------------------------------------------------------

class PriorityQueue:
    """Max-priority queue over anomalies of every type: highest score first, then more merchants affected (a shared
    incident before a single merchant), then more money involved, then the most recent, then the id (total order)."""

    def __init__(self):
        self._heap: list = []
        self._seq = itertools.count()

    def push(self, item_id: str, score: float, money: float = 0.0, end_date: str = "", merchants: int = 1) -> None:
        recency = pd.Timestamp(end_date).toordinal() if end_date else 0
        heapq.heappush(self._heap, (-float(score), -int(merchants or 1), -float(money or 0), -recency, str(item_id),
                                    next(self._seq)))

    def pop(self) -> tuple[str, float]:
        neg_score, _, _, _, item_id, _ = heapq.heappop(self._heap)
        return item_id, -neg_score

    def __len__(self) -> int:
        return len(self._heap)


def rank_items(items: pd.DataFrame, id_col: str, score_col: str, money_col: str, end_col: str,
               merchants_col: str | None = None) -> pd.Series:
    """Rank (1 = most urgent) of every item (episode or incident), popped from one PriorityQueue across all types."""
    q = PriorityQueue()
    for r in items.itertuples(index=False):
        q.push(getattr(r, id_col), getattr(r, score_col), getattr(r, money_col), getattr(r, end_col),
               getattr(r, merchants_col) if merchants_col else 1)
    rank = {}
    while q:
        rank[q.pop()[0]] = len(rank) + 1
    return pd.Series(rank, name="priority_rank")
