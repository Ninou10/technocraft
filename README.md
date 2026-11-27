# SATIM – Payment Anomaly Intelligence

**TechnoCraft 2026 · ENSIA × SATIM**

An AI engine that monitors merchants' card-payment activity, detects **operational anomalies**
(outages, drops, surges, rejection spikes, channel failures) and explains each one in plain language.
These are operational incidents only. Nothing in this project is about, labelled as, or worded as fraud.

---

## Quick start

```bash
# 1. Python 3.11+ (tested on 3.13)
pip install -r requirements.txt

# 2. Put the official files in the Data/ folder. The transaction files are NOT in the
#    repository: they contain masked card numbers, which must never be published.
#      Data/X_train_transactions.csv   Data/y_train_labels.csv  (already in the repo)
#      Data/X_test_transactions.csv    Data/y_pred_template.csv

# 3. Rebuild everything: cleaning -> split -> augmentation -> features -> model comparison -> submission
python build_data.py          # ~3-5 minutes, deterministic (seed 42)
```

This produces **`y_pred_anomalies.csv`** (`merchant_id, date, is_anomaly, anomaly_score`, 711 rows in
template order) and the model comparison in **`reports/model_comparison.md`**.

To re-score only the official test set with the already selected model:

```bash
python run_pipeline.py --test Data/X_test_transactions.csv --template Data/y_pred_template.csv
```

Every prediction is computed by code from `X_test_transactions.csv`. Nothing is edited by hand, and no
date or merchant is hard-coded.

---

## Pipeline

| # | Step | Script | Output |
|---|---|---|---|
| 1 | Clean train and official test with the same rules | `pipeline/clean.py` | `artifacts/X_*_clean.csv` + `.report.json` |
| 2 | Chronological 60 / 20 / 20 split | `pipeline/splits.py` | train Sep 01–Oct 02 · cv Oct 03–13 · test Oct 14–24 |
| 3 | Inject labelled anomalies **inside each window** | `augmentation/inject_anomalies.py` | `augmented/` |
| 4 | Check 48 data rules (privacy, duplicates, injection integrity) | `pipeline/validate_data.py` | stops the build on any failure |
| 5 | Merchant-day features, **causal** (past days only) | `pipeline/features.py` | `artifacts/features_*.csv` |
| 6 | Train 7 models on train, tune on cv, report on test | `pipeline/experiment.py` | `reports/`, `submissions/`, `models/` |
| 7 | Predict the official test with the CV-selected model | `pipeline/predict.py` | `y_pred_anomalies.csv`, `artifacts/predictions_test.csv` |

`pipeline/detect.py` is the statistical detection engine (signals, episodes, criticality, explanations).
`pipeline/evaluate.py` holds the metric functions (and an optional full-period diagnostic report).

---

## Method

### Cleaning (`pipeline/clean.py`)
- Remove exact duplicates and **hidden duplicates** (same merchant, card and second, one copy missing a value).
- Invalid amount (missing, zero or negative): **dropped** if Accepted/Refunded (an impossible record),
  **kept** if Declined/Cancelled (a real attempt; it counts for volume and rejection rate, and its amount is excluded).
- Missing channel → `Unknown` (never guessed). Missing category → the merchant's own, unique category.
- Large amounts are flagged, never removed (they *are* the amount-spike signal).
- **Privacy:** `masked_pan` is replaced by a one-way `card_token` and a `card_bin`, then deleted.

### Features (`pipeline/features.py`), one row per merchant-day
- Every merchant × day, **including zero-transaction days** (the interruption signal).
- Normal reference = median of the merchant's **previous 28 days**, weekday-adjusted. New merchants are
  compared with category peers until they have 14 days of history, which starts at their first transaction.
- Daily counts are Poisson (variance/mean = 1.02 on normal days), so each signal is an exact probability:
  `-log10(P)`, where 4 = a 1-in-10,000 day. The signals cover volume (1-day and 3-day), declines,
  cancellations, refunds, an amount shift (binomial test vs the past 75th percentile), silences,
  per-channel health and same-day network context.
- Calendar: weekday, weekend (Fri/Sat), Algerian public holidays.

### Models compared (`pipeline/experiment.py`)
| Model | Type |
|---|---|
| Statistical engine (ours) | probability signals + causal episode logic, no training labels |
| Isolation Forest | unsupervised ML |
| Logistic Regression, Random Forest, HistGradientBoosting, LightGBM | supervised ML |
| Hybrid | average of the statistical engine and LightGBM scores |

All models use the same merchant-normalised features (no merchant id, no date). The supervised models
learn from **injected** anomalies, because the train and cv windows contain no real anomaly.

### Explanations
Every flagged day gets the merchant, date, indicator, observed vs usual value, contributing factors and
a plain-language sentence, for example:

> *Rise in declined payments at MER-5940 on Saturday 17 Oct: 8 of 13 payments declined (62% vs 3% usually).
> Also: declines concentrated on TPE / POS terminal (3 of 3). A day like this would happen by chance less
> than once in 10,000 normal days for this merchant (compared with its own previous 28 days, adjusted for
> the day of the week).*

The engine refuses to output forbidden wording (fraud, suspicious, statistical jargon).

---

## Results

**Held-out TEST split, real labelled anomalies** (Oct 14–24, the 7 real episodes; never used for any choice):

| Model | Accuracy | Precision | Recall | F1 | Episode precision | Episode recall |
|---|---|---|---|---|---|---|
| Statistical engine (ours) | 99.2% | 100% | 90.3% | 94.9% | 100% | 100% |
| Hybrid (statistical + LightGBM) | 98.7% | 96.4% | 87.1% | 91.5% | 90.0% | 100% |
| LightGBM | 98.4% | 96.3% | 83.9% | 89.7% | 90.9% | 100% |
| Random Forest | 97.9% | 96.0% | 77.4% | 85.7% | 90.0% | 100% |
| HistGradientBoosting | 97.7% | 92.3% | 77.4% | 84.2% | 81.8% | 85.7% |
| Isolation Forest | 96.1% | 94.4% | 54.8% | 69.4% | 90.0% | 85.7% |
| Logistic Regression | 95.1% | 92.9% | 41.9% | 57.8% | 87.5% | 85.7% |

Accuracy is shown for completeness. With about 3% anomalous days, a model that never alerts already
scores about 97%, so F1 and episode precision (the official cap is 0.40) are the meaningful metrics.
Full CV / test / injected / official-test tables: [`reports/model_comparison.md`](reports/model_comparison.md).

**Model selection** is made on CV only (best CV episode-F1). The selected model and its threshold are
stored in `models/selected_model.json`. See the Decision Log for the selection discussion.

---

## Leakage controls
- Chronological split (date blocks), never random rows.
- All features use only days strictly before the row's date, including network-wide rates.
- Episodes are decided day by day: a later day never changes an earlier decision.
- Injected anomalies are generated separately inside each window; validated by `validate_data.py`.
- Thresholds and model choice use CV only; test labels are read only to write the report.
- The detector renames ground-truth columns before running and never reads them.

## Known limitations
- No public holiday in the labelled period: the ML models never saw one (the statistical engine handles
  holidays relative to the whole network).
- Partial outages (a till stopping mid-day at a small merchant) are the weakest detected type.
- Only 7 real labelled episodes; one episode moves episode metrics by about 14 points.
- A slow decline over weeks moves the 28-day reference with it and may not alarm.

## Data sources
- Official TechnoCraft 2026 synthetic dataset (not redistributed here).
- Algerian public holidays: Law n° 63-278 of 26 July 1963 fixing legal holidays, as amended
  (Nov 1 = Anniversary of the start of the Revolution). Islamic holiday dates are lunar estimates.

## Repository layout
```
Data/                      official files (transactions kept local, never committed)
                           + team EDA: eda.py, data_cleaning.ipynb, eda/ and eda_clean/ reports
artifacts/                 generated: cleaned data, features, predictions (not committed)
augmented/                 generated: injected-anomaly training data (not committed)
build_data.py              one-command rebuild (steps 1-7)
run_pipeline.py            official test only: clean -> features -> predict -> submission
pipeline/                  clean, splits, features, detect, experiment, predict, evaluate, validate_data
augmentation/              anomaly injection
reports/                   model comparison (D2)
submissions/               one official-test prediction file per model
models/selected_model.json CV-selected model + threshold
y_pred_anomalies.csv       official submission
DECISION_LOG.md            decisions, evidence, what would change our mind
```
