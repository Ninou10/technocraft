# Model comparison - chronological 60 / 20 / 20 split (no leakage)

| split | dates | used for |
|---|---|---|
| train | 2026-09-01 -> 2026-10-02 | fitting the models |
| cv | 2026-10-03 -> 2026-10-13 | tuning each model's threshold, choosing the winner |
| test | 2026-10-14 -> 2026-10-24 | final report only (contains all 7 real labelled episodes) |

Rows: train 2592 (158 anomaly days, all injected) - cv 902 (160, all injected) - test 924 (216: 31 real + 185 injected).

Accuracy is shown because it was asked for, but with ~2-6% anomalous days a model that never alerts
already scores ~95%: precision, recall, F1 and **episode precision** (the official cap is 0.40) matter.

## 1. CV results (used to choose)
| model | accuracy | precision | recall | f1 | pr_auc | episode_precision | episode_recall | episode_f1 | FP | FN |
|---|---|---|---|---|---|---|---|---|---|---|
| Hybrid (statistical + LightGBM) | 0.9634 | 0.97 | 0.819 | 0.888 | 0.92 | 0.953 | 0.851 | 0.899 | 4 | 29 |
| Random Forest | 0.9479 | 0.983 | 0.719 | 0.83 | 0.935 | 0.977 | 0.83 | 0.898 | 2 | 45 |
| Statistical engine (ours) | 0.9534 | 0.961 | 0.769 | 0.854 | 0.909 | 0.951 | 0.83 | 0.886 | 5 | 37 |
| LightGBM | 0.9523 | 0.976 | 0.75 | 0.848 | 0.925 | 0.952 | 0.809 | 0.875 | 3 | 40 |
| Logistic Regression | 0.9124 | 0.966 | 0.525 | 0.68 | 0.91 | 0.939 | 0.809 | 0.869 | 3 | 76 |
| HistGradientBoosting | 0.9545 | 0.984 | 0.756 | 0.855 | 0.937 | 0.949 | 0.766 | 0.848 | 2 | 39 |
| Isolation Forest | 0.9135 | 0.956 | 0.537 | 0.688 | 0.842 | 0.902 | 0.702 | 0.79 | 4 | 74 |

Statistical engine threshold search on CV:
| T_HIGH | cv_episode_f1 | cv_f1 | cv_episode_precision | cv_episode_recall |
|---|---|---|---|---|
| 3.0 | 0.85 | 0.862 | 0.87 | 0.83 |
| 3.5 | 0.886 | 0.854 | 0.951 | 0.83 |
| 4.0 | 0.864 | 0.846 | 0.927 | 0.809 |
| 4.5 | 0.85 | 0.817 | 0.925 | 0.787 |
| 5.0 | 0.824 | 0.803 | 0.921 | 0.745 |
| 5.5 | 0.805 | 0.784 | 0.943 | 0.702 |
| 6.0 | 0.805 | 0.76 | 0.943 | 0.702 |

**Winner chosen on CV: Hybrid (statistical + LightGBM)**

## 2. TEST results - REAL labelled anomalies (the 7 real episodes, never seen by any choice)
| model | accuracy | precision | recall | f1 | pr_auc | episode_precision | episode_recall | episode_f1 | FP | FN |
|---|---|---|---|---|---|---|---|---|---|---|
| Statistical engine (ours) | 0.9922 | 1.0 | 0.903 | 0.949 | 0.94 | 1.0 | 1.0 | 1.0 | 0 | 3 |
| LightGBM | 0.9844 | 0.963 | 0.839 | 0.897 | 0.934 | 0.909 | 1.0 | 0.952 | 1 | 5 |
| Random Forest | 0.9792 | 0.96 | 0.774 | 0.857 | 0.949 | 0.9 | 1.0 | 0.947 | 1 | 7 |
| Hybrid (statistical + LightGBM) | 0.987 | 0.964 | 0.871 | 0.915 | 0.944 | 0.9 | 1.0 | 0.947 | 1 | 4 |
| Isolation Forest | 0.961 | 0.944 | 0.548 | 0.694 | 0.804 | 0.9 | 0.857 | 0.878 | 1 | 14 |
| Logistic Regression | 0.9506 | 0.929 | 0.419 | 0.578 | 0.871 | 0.875 | 0.857 | 0.866 | 1 | 18 |
| HistGradientBoosting | 0.9766 | 0.923 | 0.774 | 0.842 | 0.859 | 0.818 | 0.857 | 0.837 | 2 | 7 |

## 3. TEST results - injected anomalies (types absent from y_train)
| model | accuracy | precision | recall | f1 | pr_auc | episode_precision | episode_recall | episode_f1 | FP | FN |
|---|---|---|---|---|---|---|---|---|---|---|
| HistGradientBoosting | 0.872 | 0.983 | 0.638 | 0.774 | 0.899 | 0.978 | 0.712 | 0.824 | 2 | 67 |
| LightGBM | 0.8831 | 0.984 | 0.67 | 0.797 | 0.914 | 0.976 | 0.712 | 0.823 | 2 | 61 |
| Hybrid (statistical + LightGBM) | 0.8887 | 0.97 | 0.697 | 0.811 | 0.905 | 0.951 | 0.712 | 0.814 | 4 | 56 |
| Random Forest | 0.8646 | 0.983 | 0.616 | 0.757 | 0.921 | 0.976 | 0.673 | 0.797 | 2 | 71 |
| Logistic Regression | 0.8256 | 0.969 | 0.508 | 0.667 | 0.896 | 0.95 | 0.635 | 0.761 | 3 | 91 |
| Statistical engine (ours) | 0.8776 | 0.969 | 0.665 | 0.788 | 0.894 | 0.944 | 0.635 | 0.759 | 4 | 62 |
| Isolation Forest | 0.8052 | 0.955 | 0.454 | 0.615 | 0.862 | 0.906 | 0.538 | 0.675 | 4 | 101 |

## 4. Official Data/X_test_transactions.csv (no labels: accuracy cannot be measured)
Each model refit on all labelled days with its CV threshold. What can be compared: how much each
model flags, whether it respects the Nov 1 holiday, whether it sees the Nov 5 E-commerce incident
(63/148 E-commerce payments declined network-wide, confirmed by the client to count per merchant).
| model | flagged_rows | flagged_% | episodes | agreement_with_winner_% | nov01_holiday_flags | nov05_ecom_incident_flags | file |
|---|---|---|---|---|---|---|---|
| Statistical engine (ours) | 47 | 6.6 | 24 | 98.6 | 1 | 15 | submissions/y_pred_statistical_engine.csv |
| Isolation Forest | 31 | 4.4 | 24 | 96.6 | 2 | 14 | submissions/y_pred_isolation_forest.csv |
| Logistic Regression | 38 | 5.3 | 23 | 97.9 | 4 | 12 | submissions/y_pred_logistic_regression.csv |
| Random Forest | 51 | 7.2 | 32 | 98.6 | 7 | 13 | submissions/y_pred_random_forest.csv |
| HistGradientBoosting | 53 | 7.5 | 30 | 97.5 | 9 | 9 | submissions/y_pred_histgradientboosting.csv |
| LightGBM | 48 | 6.8 | 26 | 98.5 | 8 | 8 | submissions/y_pred_lightgbm.csv |
| Hybrid (statistical + LightGBM) | 53 | 7.5 | 31 | 100.0 | 7 | 15 | submissions/y_pred_hybrid.csv |

## 5. Blind spots (what this validation cannot capture)
- **Public holidays**: none in the labelled period, so `is_holiday` is always 0 for the trained models;
  they never learned that a holiday lowers everyone's activity. The statistical engine handles it by
  design (volume judged relative to the whole network that day). Nov 1 is in the official test.
- **New merchants**: all 35 labelled merchants exist from day 1. Warm-up / category-peer references
  are only tested in simulation (MER-6060 starts on Nov 3 in the official test).
- **Real multi-merchant incidents**: none labelled; only injected outages were measured.
- **Gradual drift**: a slow decline over weeks moves the 28-day reference with it and may never alarm.
- **Small real sample**: 7 real episodes, all between Oct 17 and Oct 24 (one episode = ~14 points).
- **Supervised models learn only injected anomalies**: train / cv contain no real anomaly, so their
  view of an anomaly is shaped by our injection rules.
