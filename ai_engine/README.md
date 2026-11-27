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
  statistical.py           layer 1a - statistical engine + episodes, criticality, explanations
  logistic.py              layer 1b - logistic regression (supervised)
  autoencoder.py           layer 1c - autoencoder (normal days only, reconstruction error)
  ensemble.py              layer 2  - weighted rank average of 1a/1b/1c + holiday guard -> final output
  metrics.py               day and episode metrics (incl. PR-AUC, ROC-AUC, FPR), threshold tuning
  saved/ensemble.joblib    trained model
notebooks/results.ipynb    results: CV choices, metrics, confusion matrices, each layer vs ensemble, examples
audit/                     AUDIT.md (findings), PREREGISTRATION.md (selection rules fixed before the
                           improved run), IMPROVEMENTS.md (every change, test and old-vs-new result), audit.py,
                           new_merchant_check.py, *.json (measured results)
tests/run_checks.py        leakage / test-label / injection / end-to-end checks
train.py                   CV selection + training + evaluation
run.py                     scoring new data (what the IT team re-runs)
outputs/                   results.json, confusion_matrices.png, predictions.csv, episodes.csv
DECISION_LOG.md            decisions, evidence, what would change our mind
y_pred_anomalies.csv       official submission (run.py)
```

## How it works

```
transactions -> cleaning -> daily aggregation -> [1a] statistical engine  --\  (signals feed 1b / 1c)
                                              -> [1b] logistic regression ---> percentile ranks -> weighted mean -> threshold
                                              -> [1c] autoencoder         --/        (layer 2, weights chosen on CV)  (+ holiday guard)
```

* **Unit of analysis**: merchant-day (labels and submission are per merchant-day).
* **Normal reference**: median of the merchant's previous 28 days, weekday-adjusted; category peers for new merchants.
* **1a statistical engine**: each signal is an exact tail probability of the day's counts (`-log10 P`, 4 = a 1-in-10,000 day); episodes open at T_HIGH and continue at T_LOW. Count model: negative binomial with the dispersion estimated on the training window (1.026, i.e. practically Poisson). Writes every explanation.
* **1b logistic regression** (C = 3, chosen on CV) and **1c autoencoder** (trained on normal days only) use 24 merchant-normalised features (no merchant id, no raw size, no date, no calendar flag).
* **2 weighted rank average**: each score -> percentile vs its training distribution -> weighted mean -> threshold. The weights are chosen on CV with the rules fixed in advance in `audit/PREREGISTRATION.md`; the result is **logistic + autoencoder, equal weights, statistical score weight 0**. The statistical engine is still central: its probability signals are 11 of the 24 features, and it drives the holiday guard, the episodes, the criticality and every explanation.
* **Holiday guard**: on a public holiday only the statistical engine can raise an alert (the ML layers never saw a holiday).
* **Training data**: the labelled period has only 7 real episodes, so anomalies are injected into cloned "virtual merchants" (real rows never change). v2 adds wider random strengths, slow declines, compound failures and mild *benign* changes labelled normal (hard negatives). Surge injections use the merchant's existing customers, and each injected scenario is judged in its own copy of the real network (no fake multi-merchant incidents).

## Results (fit on train, tuned on CV, test only reported)

| set | TP | FP | FN | TN | precision | recall | F1 | PR-AUC | ROC-AUC | FPR | episode precision | episode recall | episode F1 |
|---|---|---|---|---|---|---|---|---|---|---|---|---|---|
| CV (injected) | 153 | 5 | 65 | 954 | 0.968 | 0.702 | 0.814 | 0.889 | 0.939 | 0.5% | 0.971 | 0.983 | 0.977 |
| **TEST – real anomalies** | **27** | **2** | **4** | **352** | **0.931** | **0.871** | **0.900** | **0.926** | **0.988** | **0.6%** | **0.818** | **1.000** | **0.900** |
| TEST – injected | 160 | 6 | 61 | 499 | 0.964 | 0.724 | 0.827 | 0.905 | 0.915 | 1.2% | 0.921 | 0.918 | 0.919 |

0 of 29 benign hard-negative days flagged. Details: `notebooks/results.ipynb`.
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
* No holiday in the labelled period (guard untested on labels).
* Weak on slow declines (recall 0.11) and partial outages (0.64).
