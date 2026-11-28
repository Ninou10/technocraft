# Anomaly clustering: which detected anomalies share a cause

Runs **after detection, on its output only**. It never changes `is_anomaly`, `anomaly_score` or the submission
(`run.py` checked: `y_pred_anomalies.csv` is byte-identical with and without this step).

- **Code:** `model.py`.
- **Called by:**
  - `run.py`, which writes `outputs/clusters.json`;
  - the platform, every time the Reports page or a report asks for the clusters of a period. So it always runs on
    the anomalies currently detected, live data included.

## What it does

1. **Unit:** one detected anomaly is one merchant's episode (its consecutive flagged days). A 5-day stop counts once.
2. **Describe each anomaly:**
   - problem family: low activity, declines, surge, amounts, reversals, hours;
   - type;
   - failing channel and mode (weak channel signals count);
   - merchant category;
   - time window;
   - size of the problem;
   - money.
3. **Distance between two anomalies** (0 = same pattern, 1 = nothing in common). A Gower-style weighted average over
   the parts that apply:

   | Part | Weight | Rule |
   |---|---|---|
   | family | 3.0 | different problem → 1 |
   | type | 1.0 | |
   | failing channel | 2.0 | 0.5 if only one of the two has a failing channel |
   | category | 1.5 | |
   | time gap | 2.5 | `min(gap_days / 7, 1)` |
   | size | 0.5 | same family only |

4. **Agglomerative clustering**, average linkage, cut at 0.30. Deterministic: same anomalies → same clusters.
5. **Shared patterns** of a cluster: the attributes whose most common value covers ≥ 80% of its anomalies (family,
   type, channel, category, same day, same weekday).
6. **Could it be a coincidence?**
   - k merchants are affected among the N exposed: channel users if a channel is shared, the category's merchants if
     a category is shared, otherwise every active merchant.
   - Each merchant has a chance `p = 1 − (1 − q)^W` to show this problem family in the cluster's W days by itself,
     where q is the period's rate of that family per merchant-day.
   - `chance = P(Binomial(N, p) ≥ k)`.
   - The cluster is kept only if it has **≥ 3 merchants**, **chance ≤ 1 in 1,000** and **lift ≥ 2**. Otherwise its
     anomalies stay merchant-specific and are not reported as a shared cause.

All parameters are in `PARAMS` (`model.py`).

## Output (per cluster)

| Field | Content |
|---|---|
| `id`, `rank` | e.g. `CL-20261105-declines-ecom` |
| `family`, `shared` | `[{feature, value, share}]` |
| `start`, `end`, `dates` | time window |
| `n_merchants`, `n_anomalies`, `n_merchant_days` | size |
| `channel`, `mode`, `types`, `categories` | pattern details |
| `payments_at_risk`, `unusual_value`, `criticality` | impact |
| `metrics` | refusal rate vs usual, payments vs usual, mean size |
| `test` | exposed, affected, chance, lift, cohesion |
| `merchants` | the members |

## Measured (28 Nov 2026)

| Data | Known truth | Result |
|---|---|---|
| Official test file | 5 Nov e-commerce event | **1 cluster**: e-commerce declines at 28 merchants (refusals 20.5% vs 2.9% usually), chance ≈ 1 in 10³⁰. The 10 other anomalies have nothing significant in common and stay single. |
| `test2.xlsx` | e-commerce outage planted at 15 merchants on 10 Nov | All **15/15** found, plus 1 extra merchant with e-commerce declines in the same window. A second 7-merchant cluster (12 Nov) groups channel-outage flags the detector raised there, which are not in the answers. |
| `test4.xlsx` | only unrelated single-merchant problems | **0 clusters** (correct) |

Tests: `tests/test_clustering.py`
- one-day channel outage → one cluster;
- unrelated problems → none;
- input unchanged and deterministic.

## Limits

- It groups what the detector flags: a detector false alarm repeated at several merchants becomes a cluster.
- Patterns are judged on what is in the data. A cause outside it (e.g. one acquiring bank) can only show up through
  channel, category or time.
