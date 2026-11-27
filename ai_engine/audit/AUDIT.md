# Audit of the hybrid anomaly engine

> **Status:** the fixes, their tests and an old-vs-new comparison are in `IMPROVEMENTS.md`. This file is the
> audit as it was run on the pre-audit pipeline (kept unchanged as the record).

Every number below is produced by `audit/audit.py` (raw output: `audit/audit_results.json`).
Setup: chronological split train Sep 01–Oct 02 / cv Oct 03–13 / test Oct 14–24, injection v2,
T_HIGH = 3.5 and ensemble threshold 0.9527 (both tuned on CV).

## Verdict in one paragraph

The pipeline is **technically leak-free** (a perturbation test changes nothing in the past) and
methodologically sound, but three things are weaker than they look: (1) the real test set is **not
fully blind** at the design level, because the injection strengths and the EDA used the 7 real
episodes, which all lie in the test window; (2) the three models make **strongly correlated errors**,
so the equal-weight ensemble does **not** clearly beat the statistical engine alone; on CV, a
weight search puts 0.9 on the statistical engine, 0.1 on the logistic regression and 0 on the
autoencoder; (3) CV and test contain 18–23% anomalous days against ~2–8% in reality, so precision
figures are optimistic for deployment.

---

## 1. Features

| Finding | Evidence | Action |
|---|---|---|
| No raw-size or identity features | 26 merchant-normalised features, no id / date / raw counts | keep |
| `is_holiday` is constant in the labelled period | 1 unique value | **remove from the ML layers** (it is handled by the holiday guard) |
| Two redundant pairs | Spearman: `sig_declined`~`sig_channel_declined` 0.95, `sig_drop`~`sig_channel_drop` 0.93 | optional: keep one of each; LR coefficients of correlated pairs flip sign (`surprise_channel_low_max` −0.59 vs `sig_channel_drop` +1.16), so read **contributions**, not coefficients |
| No single feature is enough | best univariate CV PR-AUC 0.58 (`sig_surge`), base rate 0.19 | combination is justified |
| Heavy tails | train-normal skew: `sig_network` 56, `trend_z_7v28` 6.6, most `sig_*` 3–4 | **transform before the autoencoder** (see §4) |
| `is_weekend` carries a coefficient (−0.36) although references are weekday-adjusted | LR coefficients | likely a dataset quirk: remove from the ML layers |
| Leakage from features | perturbation test, §7 | none |
| Context ignored | weekday (in reference), holiday (guard), network / category (signals) are covered; **time of day** is only covered by `active_hours_ratio` / `gap_excess_hours` | an intraday shape feature would help partial outages |

## 2. Synthetic anomaly injection

* **Independence across splits: correct.** Episodes are generated inside one window; virtual merchants are restricted to their window when the rows are built.
* **Realism (median features, real vs injected, same type)**: surges match (`sig_surge` 12 vs 12, `log_count_ratio` 1.16 vs 1.13). Injected drops are a bit stronger (`sig_drop` 3.4 vs 2.6). Injected rejection and amount spikes are **weaker** than the real ones (`sig_declined` 4.8 vs 6.5, `sig_amount_high` 5.0 vs 8.8), which is the intended effect of the wider v2 range.
* **Artifact detector**: a classifier trying to tell injected anomaly days from real ones reaches **ROC-AUC 0.63** overall. That is modest, so injected anomalies are mostly realistic. Per type: INTERRUPTION 0.82, SPIKE_DECLINED 0.75 (distinguishable), DROP_VOLUME 0.55 (realistic). Only 31 real days, so these are noisy.
* **Two concrete artifacts**:
  * Surge injection adds **brand-new card tokens**: `new_card_share_excess` is +0.14 on injected surges but **−0.11 on real surges**. Real surges come from existing customers. → drop the new-card assumption.
  * `sig_network` is the strongest give-away feature (+2.3): a clone breaks while its source twin stays normal, which gives a network signature real anomalies do not have.
* **Class balance**: train 6.3%, cv **18.5%**, test **22.7%** anomalous days, against 1.6% in the real labels. CV thresholds and all precision figures are measured at an unrealistically high prevalence.
* **Taxonomy coverage**: point (1-day interruption, spikes), contextual (everything is judged against the merchant's own weekday-adjusted past), collective (multi-day episodes, TREND_DECLINE), feature-correlation (COMPOUND drop + declines, channel-mix outages). Missing: intraday pattern shifts.
* **Genuine behaviour or injection rules?** Mostly genuine: the LR trained only on injected positives reaches real-test ROC-AUC 0.99, and its largest contributions on real anomalies are interpretable signals (interruption 3.8, amount 1.6, surge 1.2). But see §7: the injection was calibrated on the real episodes, so this is not fully independent proof.

## 3. Statistical engine

* **Assumption** (Poisson counts): var/mean of daily counts = **1.00**; dispersion against the model's own reference = **1.18**, i.e. ~18% over-dispersion. p-values are slightly too small, so there are slightly more alarms than nominal. → multiply variance by 1.18 or use a negative binomial.
* **Robustness**: 28-day median reference (robust to past outages); but the window drifts with a slow decline: TREND_DECLINE recall **0.07**.
* **Multivariate**: signals are univariate and combined by max (plus Fisher for partial outages); joint patterns are weaker (COMPOUND 0.83 vs autoencoder 1.00).
* **Threshold**: T_HIGH 3.5 chosen on CV. Observed false-positive rate: 0.8% on CV normal days, 0.4% on injected-test normal days, **0 on real normal days**.
* **Complementary?** It is the **best single model** on real data (F1 0.949, 0 FP) and has the lowest FPR. It is the anchor, not just one voter.

## 4. Autoencoder

* Trained on normal days only (3 179 rows, **0 anomalies**, 43 benign hard negatives): correct.
* No overfitting: median error on train normal 0.1454 vs CV normal 0.1457.
* Separation: median anomaly error is 28.5× the normal one, but **19% of CV anomalies score below the 95th percentile of normal days** (it reconstructs about 1 in 5 anomalies well; mostly subtle drops / trends).
* **Error dominated by heavy-tailed features**: on normal days `trend_z_7v28` (13%), `sig_partial` (11%) and `sig_network` (10.5%) make up 35% of the error. Noise in those features drives false alarms: the autoencoder has the **highest FPR (4.75%)**.
  → apply a quantile or log transform to heavy-tailed features, or divide each feature's error by its normal-day mean error before averaging.
* Architecture 26-26-9-26-26 (tanh, early stopping): reasonable for 26 partly redundant features.
* Feature-wise errors are already exported (`autoencoder_top_features`) and useful for explanations.

## 5. Logistic regression

* **Labels**: train / cv contain no real anomaly, so supervision is **entirely synthetic** before test. That is the main risk, mitigated by the real-test ROC-AUC 0.99.
* Scaling fitted inside a pipeline on TRAIN only: correct. `class_weight="balanced"`: handles 6.3% positives.
* **Calibration**: balanced weights inflate probabilities. Not a problem for fusion (ranks are used); calibrate (e.g. isotonic on CV) only if probabilities are shown to operators.
* Regularisation C = 0.5 is fixed, not tuned → tune on CV.
* **Explainability**: for a linear model, exact SHAP values = coefficient × standardised value (no library needed); computed in the audit.

## 6. Fusion

Rank-transformed scores (raw scales are not comparable). Every row: fit on train, threshold on CV.

| model | CV episode-F1 | CV PR-AUC | real F1 | real episode precision | real FP / FN | real ROC-AUC | injected episode-F1 | injected FPR |
|---|---|---|---|---|---|---|---|---|
| S (statistical) | 0.918 | 0.843 | **0.949** | **1.000** | **0 / 3** | 0.978 | **0.940** | **0.4%** |
| L (logistic) | 0.930 | 0.870 | 0.821 | 0.818 | 2 / 8 | **0.990** | 0.903 | 1.0% |
| A (autoencoder) | 0.927 | 0.847 | 0.885 | 0.818 | 3 / 4 | 0.972 | 0.893 | 4.8% |
| S+L | 0.923 | 0.871 | 0.897 | 0.909 | 1 / 5 | 0.987 | 0.920 | 1.2% |
| S+A | 0.930 | 0.859 | 0.900 | 0.818 | 2 / 4 | 0.979 | 0.912 | 1.4% |
| L+A | 0.934 | **0.872** | 0.881 | 0.833 | 2 / 5 | 0.986 | 0.920 | 1.2% |
| **S+L+A (current)** | 0.932 | 0.871 | 0.900 | 0.818 | 2 / 4 | 0.986 | 0.920 | 1.2% |
| **weighted, CV-chosen w(S,L,A) = (0.9, 0.1, 0)** | 0.945 | 0.856 | 0.933 | 0.889 | 1 / 3 | 0.981 | 0.919 | 1.2% |
| S+L+A, min-max raw average | 0.940 | 0.871 | 0.900 | 0.818 | 2 / 4 | 0.991 | 0.919 | 1.2% |
| majority vote 2-of-3 | **0.946** | 0.765 | 0.900 | 0.818 | 2 / 4 | 0.951 | 0.920 | 1.2% |

* **Errors are strongly correlated**: Spearman rank correlation on anomalies 0.74–0.87; Jaccard overlap of missed days 0.62–0.75. 53 of 218 CV anomaly days are missed by **all three** models; only 9 are caught by exactly one. The ensemble's possible gain is small.
* **The equal-weight ensemble does not beat the statistical engine on test** (real F1 0.900 vs 0.949; injected episode-F1 0.920 vs 0.940). On CV the gaps are 1–3 episodes out of ~60: noise.
* **CV-weighted fusion** (0.1 grid, chosen on CV only) puts **0.9 on S, 0.1 on L, 0 on A**. It is the best continuous fusion on CV and also better than the equal average on real test (1 FP / 3 FN). Caveat: 66 weight combinations searched on ~60 CV episodes, so it is mildly optimistic.
* **Majority vote**: best CV episode-F1, but the score has only 4 levels (PR-AUC 0.77) and the submission needs a graded `anomaly_score`. Rejected.
* **No model dominates the equal average**; the weighted version is dominated by S by design.

## 7. Leakage and experimental design

* **Perturbation test (strongest check)**: all transactions after Oct 10 were deleted, then everything was recomputed. Across 1 365 earlier merchant-days, **0** feature values changed (max abs change 0.0) and **0** statistical-engine decisions changed. Features and episode logic are causal.
* Chronological split (not random), the right choice for time series; scalers fitted on train only; T_HIGH, thresholds and weights fitted on CV; test labels never used in code.
* **Design-level leakage (not in the code, in the process)**:
  1. All 7 real episodes are in the **test** window (Oct 17–24). The v1 injection strengths were *calibrated on those episodes*, and the EDA examined them while designing features. The real test is therefore a development set, not a blind one.
  2. During development we compared injection v1 vs v2 and the average vs stacking partly on test results. The choice of the equal average was influenced by stacking's real-test precision.
  → Report the real-test numbers as **optimistic**. The only blind evaluation is the official hidden test. From now on, choose by a CV rule written down in advance.
* Clones' normal days in the test window copy real test days, which inflates true negatives in the injected test (an evaluation weighting issue, not leakage).

## 8. Metrics (summary)
All of precision / recall / F1 / PR-AUC / ROC-AUC / FPR / confusion matrices are reported per set in
`notebooks/results.ipynb` and in the table above. Per injected type (ensemble): surge 1.00, interruption 1.00,
compound 0.92, channel outage 0.88, rejection spike 0.83, amount spike 0.67, drop 0.65, partial 0.57,
**trend 0.11** (every model ≤ 0.11). FPR on normal days: S 0.4%, L 1.0%, ensemble 1.2%, A 4.8%.

## 9. Baselines and extras

| Addition | Verdict |
|---|---|
| Isolation Forest | already tested: worse than the autoencoder (CV PR-AUC 0.73 vs 0.83 on all features, 0.88 vs 0.91 after selection). Keep as the documented rejected baseline only |
| Robust statistics | median references are already used; add the **over-dispersion correction (×1.18)** |
| Feature-level AE errors | already in the output; normalise per feature (§4) |
| SHAP for LR | use exact linear contributions (coef × z); a SHAP library adds nothing for a linear model |
| Disagreement analysis | 4.1% of CV rows have the models disagreeing: expose it as a **"low confidence – review"** flag in triage (extension E3) rather than as another vote |

## Prioritised fixes

1. **Fusion weights from CV**: switch to the CV-chosen weights (0.9 S / 0.1 L), or simply S + L. Keep the autoencoder for explanations and disagreement flags, not for the vote.
2. **Autoencoder input transform** (quantile / log on heavy-tailed features), then re-check its weight on CV.
3. **Surge injection**: remove the brand-new-card assumption.
4. Remove `is_holiday` and `is_weekend` from the ML features.
5. Over-dispersion correction in the statistical engine; tune LR `C` on CV.
6. Present the real-test results as optimistic (design-level leakage) in D2 and the Q&A.
