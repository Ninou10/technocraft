"""The team's anomaly list (docs/anomaly_types/README.md) and the code: every detected anomaly and every rule hit gets
its ID and name in that list. Display only: it never changes a flag, a score or a type used by the models.

Engine names are kept inside the code (the trained models and the priority score are keyed on them); the list names
(e.g. CHANNEL_DROP -> N4 CHANNEL_SILENT) are what operators see.
"""
from __future__ import annotations

import numpy as np
import pandas as pd

# engine anomaly type (+ sub-type) -> (ID, name in the team's list)
TYPE_CATALOG = {
    "DROP_VOLUME": ("S1", "DROP_VOLUME"),
    "ATYPICAL_SURGE": ("S2", "ATYPICAL_SURGE"),
    "SPIKE_AMOUNT": ("S2", "SPIKE_AMOUNT"),
    "SPIKE_DECLINED": ("S3", "SPIKE_DECLINED"),
    "INTERRUPTION": ("S4", "INTERRUPTION"),
    "PARTIAL_OUTAGE": ("S4", "PARTIAL_OUTAGE"),
    "CHANNEL_DROP": ("N4", "CHANNEL_SILENT"),
    "CHANNEL_DECLINED": ("N5", "CHANNEL_REFUSING"),
    "CHANNEL_OUTAGE": ("N6", "NETWORK_CHANNEL_OUTAGE"),
    "CANCELLATION_SPIKE": ("N8", "CANCELLATION_SPIKE"),
    "REFUND_SPIKE": ("N9", "REFUND_SPIKE"),
    "UNUSUAL_HOURS": ("X1", "UNUSUAL_HOURS"),
    "AMOUNT_DROP": ("X2", "AMOUNT_DROP"),
    "CONTACTLESS_OVER_LIMIT": ("R1", "CONTACTLESS_OVER_LIMIT"),
    "FOOD_AMOUNT_OVER_LIMIT": ("R2", "FOOD_AMOUNT_OVER_LIMIT"),
}
SUBTYPE_CATALOG = {"SUSTAINED_DROP": ("N1", "SUSTAINED_DROP")}   # a sub-type that is its own type in the list

# business rule (models/rules.py) -> (ID, name in the team's list)
RULE_CATALOG = {
    "CONTACTLESS_CAP": ("R1", "CONTACTLESS_OVER_LIMIT"),
    "FOOD_AMOUNT_LIMIT": ("R2", "FOOD_AMOUNT_OVER_LIMIT"),
    "CATEGORY_AMOUNT_SPIKE": ("R3", "CATEGORY_AMOUNT_SPIKE"),
    "REFUNDS_ABOVE_SALES": ("N9", "REFUND_SPIKE (refunds above the day's sales)"),
    "DOUBLE_RECORD": ("N10", "DOUBLE_CHARGE"),
    "RETRY_DECLINED": ("R4", "RETRY_AFTER_DECLINE"),
    "ZERO_OR_TINY_AMOUNT": ("R5", "ZERO_OR_TINY_AMOUNT"),
}


def catalog_of(anomaly_type: str, subtype: str = "") -> tuple[str, str]:
    """(ID, list name) of an anomaly; ('', '') for a normal day."""
    if subtype in SUBTYPE_CATALOG:
        return SUBTYPE_CATALOG[subtype]
    return TYPE_CATALOG.get(anomaly_type, ("", ""))


def add_catalog(pred: pd.DataFrame) -> pd.DataFrame:
    """Add catalog_id / catalog_type to every flagged merchant-day (empty on normal days)."""
    out = pred.copy()
    t = out.get("anomaly_type", pd.Series("", index=out.index)).fillna("").astype(str)
    sub = out.get("anomaly_subtype", pd.Series("", index=out.index)).fillna("").astype(str)
    pairs = [catalog_of(a, s) for a, s in zip(t, sub)]
    flagged = out["is_anomaly"].eq(1).to_numpy()
    out["catalog_id"] = np.where(flagged, [p[0] for p in pairs], "")
    out["catalog_type"] = np.where(flagged, [p[1] for p in pairs], "")
    return out


def rule_catalog(rules: pd.Series) -> tuple[pd.Series, pd.Series]:
    """(catalog_id, catalog_type) of business-rule hits."""
    pairs = rules.map(lambda r: RULE_CATALOG.get(r, ("", r)))
    return pairs.str[0], pairs.str[1]
