# AI engine – payment anomaly detection (SATIM × TechnoCraft 2026)

Detects **operational anomalies** (outages, drops, surges, rejection spikes, channel failures) in
merchants' daily payment activity and explains each one in plain language.
These are operational incidents only: nothing here is about, labelled as, or worded as fraud.

## Quick start

```bash
pip install -r requirements.txt

# put the official files in data/raw/ (transaction files are never committed: masked card numbers)
#   data/raw/X_train_transactions.csv   data/raw/y_train_labels.csv
#   data/raw/X_test_transactions.csv    data/raw/y_pred_template.csv

python train.py --force   # clean -> inject -> daily -> CV selection + train + evaluate -> models/saved/ensemble.joblib
                          #   (+ priority score -> models/saved/priority.joblib)
python train_priority.py  # only re-learn the priority score for the saved model (detection untouched)
python run.py             # score X_test_transactions.csv -> y_pred_anomalies.csv + outputs/predictions.csv

python tests/run_checks.py         # leakage, "no test labels used", injection, end-to-end checks
```

## Layout

```
data/
  raw/                     official CSV files (not committed)
  cleaning.py              cleaning rules for any new transaction file (duplicates, invalid amounts,
                           missing channel / category, card numbers -> one-way token)
  daily_features.py        transactions -> one row per merchant-day (counts, rates, reference = the
                           merchant's own normal, probability signals, network context, trend)
  injection.py             labelled anomaly injection for training (v1 calibrated, v2 = default)
  splits.py                chronological 60 / 20 / 20 split
  eda/EDA.ipynb            the team's exploratory analysis
  eda/data_cleaning_exploration.ipynb   the team's cleaning exploration
models/
  statistical.py           layer 1a - statistical engine + episodes, severity 0-100, sub-types, incidents, explanations
  logistic.py              layer 1b - logistic regression (supervised)
  autoencoder.py           layer 1c - autoencoder (normal days only, reconstruction error)
  ensemble.py              layer 2  - rank fusion + decision layer (statistical backbone, learned layers open /
                           continue episodes) -> final output
  traps.py                 trap layer: vetoes and "Checked: ..." notes (holiday, new merchant, catch-up after an
                           interruption, incomplete last day, shared network cause, recent incident, data quality)
  priority.py              AFTER detection: priority score 0-100 (learned per type), criticality, priority queue;
                           replaces the hand-set severity (request: ../docs/business/PRIORITY_SCORE_REQUEST.md)
  catalog.py               the team's anomaly list (docs/anomaly_types/README.md): ID / name of every anomaly and rule
  lifecycle.py             merchant life cycle watch, info only: N3 new merchant profile, N11 churn risk
  rules.py                 business rules beside the engine (contactless cap, double records, retries, zero amounts);
                           never used for y_pred_anomalies.csv
  metrics.py               day and episode metrics (incl. PR-AUC, ROC-AUC, FPR, false alarms x4), threshold tuning
  saved/ensemble.joblib    trained model
notebooks/results.ipynb    results: CV choices, metrics, confusion matrices, each layer vs ensemble, examples
audit/                     AUDIT.md (findings), PREREGISTRATION.md (selection rules fixed before the
                           improved run), IMPROVEMENTS.md (every change, test and old-vs-new result), audit.py,
                           new_merchant_check.py, *.json (measured results)
tests/run_checks.py        leakage / test-label / injection / end-to-end checks
train.py                   CV selection + training + evaluation
run.py                     scoring new data (what the IT team re-runs)
outputs/                   results.json, confusion_matrices.png, predictions.csv, episodes.csv,
                           incidents.csv (one row per shared cause, triage order), rule_alerts.csv, network_findings.json
DECISION_LOG.md            decisions, evidence, what would change our mind
y_pred_anomalies.csv       official submission (run.py)
```

## How it works

```
transactions -> cleaning -> daily aggregation -> reference (own history, category peers, day factors)
             -> [1a] statistical engine (probability signals, episodes) --\
             -> [1b] logistic regression -----------------------------------> rank fusion (statistical + logistic)
             -> [1c] autoencoder (explains: top unusual features)          |
             -> decision layer (statistical alerts stand; learned layers open with evidence / continue the same problem)
             -> trap layer (veto or note) -> type, sub-type, incident               (detection ends here)
             -> priority score 0-100 + criticality + priority queue (models/priority.py) -> outputs
```

**Priority score (after detection, `models/priority.py`, D-49).** It ranks days the detector has already flagged.
It never writes `is_anomaly` or `anomaly_score`, and detection never reads it (checks 5a-5e).
- **Parameters**: the inputs of the repo's severity: signal strength, size of the problem, money involved, duration,
  recurrence, merchant size and merchants affected.
- **Weights**: learned from the labels, per anomaly type, all ≥ 0.
- **Thresholds**: t1 is the best anomaly / normal cut on CV. t2-t4 are quantiles of the type's labelled anomalies;
  a serious type reaches HIGH sooner.
- **Mapping**: a smooth, strictly increasing f gives f(t1..t4) = 20 / 40 / 60 / 80.
- **Scores**: a flagged day scores max(20, f(x)); a normal day stays below 20.
- **Always 100**: an accepted contactless payment above 2,500 DZD (`rules.py` CONTACTLESS_CAP), and a channel-outage
  network incident (each member merchant keeps its own score).
- **Levels**: LOW 20-40 · MEDIUM 40-60 · HIGH 60-80 · CRITICAL 80-100.
- **Queue**: one priority queue (score, then merchants affected, then money, then most recent) ranks episodes and incidents.

Learned values are in `outputs/priority.json`.

Round 3 (27 Nov, `DECISION_LOG.md` D-26 to D-36): near duplicates merged, negative amounts fixed, zero / missing amounts
kept for counts, amount spikes tested on the size of the shift, holidays judged per category, network-wide incidents
extended to every merchant they reached, decision layer chosen with false alarms weighted x4, trap layer, severity 0-100.

* **Unit of analysis**: merchant-day (labels and submission are per merchant-day).
* **Normal reference**: median of the merchant's previous 28 days, weekday-adjusted; category peers for new merchants.
* **1a statistical engine**: each signal is an exact tail probability of the day's counts (`-log10 P`, 4 = a 1-in-10,000 day); episodes open at T_HIGH and continue at T_LOW. Count model: negative binomial with the dispersion estimated on the training window (1.01, i.e. practically Poisson). Writes every explanation.
* **1b logistic regression** (C = 1, chosen on CV) and **1c autoencoder** (trained on normal days only) use 24 merchant-normalised features (no merchant id, no raw size, no date, no calendar flag).
* **2 rank fusion + decision layer**: each score -> percentile vs its training distribution -> mean of the chosen layers (round 3: **statistical + logistic**, best CV PR-AUC). The statistical engine's alerts always stand; the learned layers may open an episode (fused score >= threshold AND statistical evidence >= 2.5) or continue one while the same kind of problem goes on. Chosen on CV with every false alarm weighted x4 (`audit/PREREGISTRATION.md`, round 3).
* **Trap layer** (`models/traps.py`): on a public holiday and for merchants with < 14 days of history only the statistical engine can raise an alert; a surge right after an interruption is catch-up; an incomplete last day is not judged; every explanation lists what was checked.
* **Training data**: the labelled period has only 7 real episodes, so anomalies are injected into cloned "virtual merchants" (real rows never change). v2 adds wider random strengths, slow declines, compound failures and mild *benign* changes labelled normal (hard negatives). Surge injections use the merchant's existing customers, and each injected scenario is judged in its own copy of the real network (no fake multi-merchant incidents).

## Results (fit on train, tuned on CV, test only reported)

| set | TP | FP | FN | TN | precision | recall | F1 | PR-AUC | ROC-AUC | FPR | episode precision | episode recall | episode F1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CV (injected) | 160 | 4 | 73 | 973 | 0.976 | 0.687 | 0.806 | 0.901 | 0.944 | 0.4% | 1.000 | 0.810 | 0.895 |
| **TEST – real anomalies** | **28** | **0** | **3** | **354** | **1.000** | **0.903** | **0.949** | **0.956** | **0.990** | **0.0%** | **1.000** | **1.000** | **1.000** |
| TEST – injected | 182 | 0 | 76 | 545 | 1.000 | 0.705 | 0.827 | 0.934 | 0.948 | 0.0% | 1.000 | 0.882 | 0.938 |

Round 3. Before round 3 the real test was 27 / 2 / 4 (episode precision 0.818); the CV and injected sets were
regenerated in round 3, so compare those inside the round only (`outputs/results.json`, `audit/round3_ablation.csv`).
0 of 40 benign hard-negative days flagged. Details: `notebooks/results.ipynb`.
Old vs improved pipeline on identical evaluation sets: `audit/IMPROVEMENTS.md` (in short: same results on the
real anomalies; differences on the injected sets are within bootstrap noise).
A second round (slow-decline signal + early-stop feature) was tested and **rejected** by the pre-registered rule:
it did not detect more slow declines and added false alarms (`audit/IMPROVEMENTS.md` §8; code kept, switched off
with `USE_TREND = False` in `train.py`).

## Known limits
* 7 real labelled episodes, all in the test window: one episode moves episode metrics by ~14 points, and the
  injection strengths and the EDA used them, so the real-test numbers are optimistic (`audit/AUDIT.md` §7).
* CV and test are 18–23% anomalous (injections) vs ~1.6% in the real labels: at the real prevalence, the
  ensemble's precision would be ~0.72 on real days and ~0.50 on injected-test days (statistical engine alone: 1.00 / 0.85).
* The supervised layer learns from injected anomalies.
* No holiday and no real network incident in the labelled period: the category holiday factor and the network
  extension only act on the official test (1 Nov, 5 Nov) and are untested on labels.
* Weak on slow declines (recall 0.25) and partial outages (0.67); injected channel outages at small merchants 0.46.
* 5 Nov: 14 merchants join the e-commerce incident because the rest of the network was still failing (D-30). If the
  hidden labels only count clearly hit merchants, these are false single-day episodes.
