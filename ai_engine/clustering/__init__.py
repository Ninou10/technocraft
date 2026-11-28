"""Anomaly clustering: group the DETECTED anomalies into clusters that share a pattern (root-cause analysis).

Runs after detection, on its output only: it never changes is_anomaly, anomaly_score or any detection column.
Entry point: `cluster_anomalies(days)` -> {"clusters": [...], "summary": {...}}. Design: README.md in this folder.
"""
from .model import PARAMS, AnomalyClusterer, cluster_anomalies

__all__ = ["PARAMS", "AnomalyClusterer", "cluster_anomalies"]
