# Post-audit improvements: what changed and what it achieved

> **Final cleanup note:** the development scripts, baseline models and logs cited below (`compare_old_new.py`,
> `regression_check.py`, `compare_round2.py`, `round2_trend_diagnosis.py`, `reproduction_check.py`, `baseline*/`,
> `round2_rejected/`, `*.log`) were removed before pushing. Their measured results are kept here and in the JSON files of
> this folder (`comparison.json`, `comparison_round2.json`, `round2_trend_diagnosis.json`, `audit_results.json`).

Selection rules were written **before** the improved run (`PREREGISTRATION.md`, 03:42; run started 03:46).
Every number below comes from a file in this repository: `outputs/results.json` (improved run),
`audit/comparison.json` (old vs new on identical data), `audit/audit_results.json` (re-audit) vs
`audit/baseline/audit_results_old.json`, and `tests/checks*.log`.

## Bottom line

* **Verified:** the leakage and data-realism problems are fixed and tested. Selection provably never reads
  test labels; deleting future data changes nothing in the past; the injection artifact detector dropped from
  AUC 0.626 to **0.511** (chance); `sig_network` is no longer a give-away.
* **Not verified:** a performance gain. On identical evaluation sets the improved ensemble gives **the same
  predictions on the real anomalies** (27 TP / 2 FP / 4 FN / 352 TN) and differences on injected anomalies that
  are **within bootstrap noise** (day F1 +0.009 to +0.012, 95% CI includes 0; episode-F1 −0.001).
* Two of the audit's recommendations were **rejected by the data** (autoencoder log transform, the 1.18
  over-dispersion estimate). They are reported below, not hidden.

## 1. Modifications

| # | Change | Why (audit evidence) | Files |
|---|---|---|---|
| F1 | v2 surge injection uses the merchant's **existing customers** instead of brand-new card tokens; random stream kept identical so nothing else in the injection changes | real surges: new-card share −0.11; injected: +0.14 | `data/injection.py` (`inj_surge(new_cards=)`) |
| F2 | **Scenario-aware network check** for simulated data: each injected scenario is judged in a copy of the real network where only its own merchants are replaced. Real data is unaffected (no virtual merchants) | `sig_network` was the top give-away (+2.34): unrelated single-merchant injections on the same day added up to fake multi-merchant incidents | `data/injection.py` (`add_network_world`), `models/statistical.py` (`_world_counts`) |
| F3 | `is_holiday` and `is_weekend` removed from the ML features (26 → 24). The holiday guard still uses `is_holiday` | `is_holiday` constant in the labelled period; `is_weekend` had a coefficient although references are weekday-adjusted | `models/ensemble.py` |
| R1 | Count model option: negative binomial with dispersion φ **estimated on the TRAIN window** (days with ≥ 14 days of history), each model with its own CV-tuned T_HIGH | audit measured 1.18 over-dispersion | `data/daily_features.py` (`count_cdf`, `count_sf_ge`, `dispersion=`), `models/statistical.py`, `train.py` (`select_engine`) |
| R2 | Logistic regression `C` chosen on CV (grid 0.01–3) | `C` was fixed at 0.5 | `train.py` (`select_lr_c`), `models/ensemble.py` |
| R3 | Autoencoder variants (signed-log input, per-feature error normalisation) chosen on CV | heavy-tailed features dominated the error | `models/autoencoder.py`, `train.py` (`select_ae`) |
| R4 | **Fusion weights chosen on CV** (7 fixed combinations + a 0.1-grid weighted search, parsimony tie-break) | equal weights were not justified; errors are correlated | `models/ensemble.py` (`weights`, `combine`), `train.py` (`select_fusion`) |
| M | ROC-AUC added to the metrics; precision re-weighted to the real prevalence in the comparison | audit §8 | `models/metrics.py`, `audit/compare_old_new.py` |
| P | `run.py` builds features with the model's own count model; exits with a clear message if the saved model cannot be loaded; `requirements.txt` **pinned** to the versions that trained it | found while testing: the Jupyter kernel's scikit-learn 1.7.2 cannot load a 1.9.1 pickle; the IT team's re-run would have failed the same way | `run.py`, `requirements.txt` |

Saved models from before these changes keep their old behaviour (all new options default to the old one).

**New files:** `audit/PREREGISTRATION.md`, `audit/regression_check.py`, `audit/compare_old_new.py`,
`audit/IMPROVEMENTS.md`, `audit/baseline/` (pre-audit model and results), `tests/run_checks.py`.
**Updated:** `train.py`, `run.py`, `models/{statistical,autoencoder,ensemble,metrics}.py`,
`data/{injection,daily_features}.py`, `audit/audit.py`, `README.md`, `requirements.txt`, `.gitignore`,
`notebooks/results.ipynb`.

## 2. What CV selected (pre-registered rules)

| rule | candidates (CV) | chosen |
|---|---|---|
| R1 count model | Poisson: T_HIGH 3.0, episode-F1 0.944 · NB (φ = **1.026**): T_HIGH 3.5, 0.938 | NB (within the 0.01 tie; φ ≈ 1 so practically Poisson) |
| R2 LR `C` | CV PR-AUC 0.872 (0.01) → 0.884 (3.0), almost flat | 3.0 (edge of the grid) |
| R3 autoencoder | standard 0.863 · signed-log 0.833 · signed-log + normalised 0.850 | **standard** – the audit's transform was worse |
| R4 fusion | S 0.957 · L 0.960 · A 0.938 · S+L 0.969 · S+A 0.966 · **L+A 0.977** · S+L+A 0.966 · W* (0, 0.4, 0.6) 0.984 | **L+A, equal weights** (tied with W*, fewer parameters). Statistical score weight 0 |

## 3. Tests and experiments run

| check | result |
|---|---|
| Regression: old saved model + new code on old data reproduces the old results (CV, real test, injected test) | **identical** on every count and metric |
| Leakage: delete all transactions after Oct 10 / Oct 20 and rebuild – nothing before the cut-off may change | **0 changes** (1 365 / 1 715 merchant-days, features and decisions) |
| Test labels: wipe every test-window label and re-run the whole selection | **identical choices** (T_HIGH, φ, threshold, weights, C, autoencoder) |
| Injection: episodes inside their window; no brand-new card tokens in v2; surge fix isolated (same 209 episodes, merchants, dates) | pass |
| End to end: `run.py` on "new" data (Oct 14–24) reproduces the evaluation; no card-number column; no forbidden wording | pass (27 TP / 2 FP in both) |

Logs: `tests/checks.log` = first full run (evidence for the label-wipe check; its two leakage "failures" are
the CSV artifact explained here); `tests/checks_quick.log` = clean re-run after the fix (9/9; the label-wipe
check is skipped in quick mode because it retrains everything).

Note: the first run of the leakage check reported a change of 4.9e-15. Diagnosis: the reference table had been
read back from CSV (pandas' default float parser is not round-trip exact); built in memory on both sides the
change is exactly 0 for all 130 numeric columns under both count models. The check now compares in-memory tables
and still requires exact equality.

## 4. Old vs improved, identical evaluation sets

`real` = test window, real merchants (7 episodes) · `inj_old` = the old injected test set ·
`inj_new` = new injection + scenario-aware network check. "prec@1.6%" = precision re-weighted to the real
anomaly prevalence (CV / test are 18–23% anomalous).

**Ensemble**

| set | version | precision | recall | F1 | PR-AUC | ROC-AUC | FPR | ep. precision | ep. recall | ep. F1 | TP/FP/FN/TN | prec@1.6% |
|---|---|---|---|---|---|---|---|---|---|---|---|---|
| real | old | 0.931 | 0.871 | 0.900 | 0.929 | 0.986 | 0.56% | 0.818 | 1.000 | 0.900 | 27/2/4/352 | 0.722 |
| real | new | 0.931 | 0.871 | 0.900 | 0.926 | 0.988 | 0.56% | 0.818 | 1.000 | 0.900 | 27/2/4/352 | 0.722 |
| inj_old | old | 0.963 | 0.706 | 0.815 | 0.908 | 0.925 | 1.19% | 0.922 | 0.918 | 0.920 | 156/6/65/499 | 0.497 |
| inj_old | new | 0.964 | 0.719 | 0.824 | 0.897 | 0.914 | 1.19% | 0.921 | 0.918 | 0.919 | 159/6/62/499 | 0.502 |
| inj_new | old | 0.963 | 0.706 | 0.815 | 0.912 | 0.926 | 1.19% | 0.922 | 0.918 | 0.920 | 156/6/65/499 | 0.497 |
| inj_new | new | 0.964 | 0.724 | 0.827 | 0.905 | 0.915 | 1.19% | 0.921 | 0.918 | 0.919 | 160/6/61/499 | 0.504 |

Paired bootstrap over merchants (new − old, 2 000 resamples):

| set | day F1 | episode F1 | FPR |
|---|---|---|---|
| real | 0.000 (identical predictions) | 0.000 | 0.000 |
| inj_old | +0.009 [−0.008, +0.027] | −0.001 [−0.003, +0.001] | 0.000 |
| inj_new | +0.012 [−0.003, +0.029], P(new better) 0.90 | −0.001 [−0.003, +0.001] | 0.000 |

Recall per type (inj_new, old → new): compound 0.92 → 1.00, rejection spike 0.83 → 0.92, partial outage
0.57 → 0.64, drop 0.65 → 0.69, amount spike 0.67 → 0.63, trend 0.11 → 0.11; surge, interruption 1.00; channel
outage 0.88; benign false alarms 0/29 → 0/29. Each type has only 10–40 test days, so none of these moves is significant on its own.

**Statistical engine alone** (old = new: the φ = 1.026 change has no measurable effect)

| set | precision | recall | F1 | PR-AUC | ROC-AUC | FPR | ep. F1 | TP/FP/FN/TN | prec@1.6% |
|---|---|---|---|---|---|---|---|---|---|
| real | 1.000 | 0.903 | 0.949 | 0.940 | 0.978 | 0.00% | 1.000 | 28/0/3/354 | 1.000 |
| inj_old | 0.988 | 0.715 | 0.829 | 0.901 | 0.917 | 0.40% | 0.940 | 158/2/63/503 | 0.749 |
| inj_new | 0.994 | 0.701 | 0.822 | 0.906 | 0.918 | 0.20% | 0.939 | 155/1/66/504 | 0.854 |

## 5. Re-audit (old → new pipeline)

| measure | old | new |
|---|---|---|
| artifact detector ROC-AUC (injected vs real anomalies) | 0.626 | **0.511** |
| top give-away feature | `sig_network` +2.34 | none dominant (largest \|coef\| 1.25) |
| injected surges, new-card share (real: −0.11) | +0.14 | −0.37 |
| leakage perturbation | 0 | 0 |
| anomaly days caught by exactly one model (CV) | 9 / 218 | 22 / 218 |
| autoencoder: top-3 features' share of the error | 0.345 | 0.330 |

## 6. Verified vs still needs real-world validation

**Verified by tests in this repository**
* No temporal leakage (perturbation test, exact).
* No test-label use in any selection (label-wipe test).
* Injected anomalies no longer carry the fake-network artifact (artifact AUC 0.626 → 0.511; `sig_network` gone).
* Surge injections no longer invent new customers.
* The code changes alone do not alter behaviour (regression check), and `run.py` reproduces `train.py`.
* Reproducibility hazard removed (pinned versions, clear load error).

**Not verified (within noise, or untestable here)**
* Any detection-performance gain of the improved ensemble: identical on real anomalies, bootstrap intervals include 0 on injected ones.
* Behaviour on the official test: holidays (Nov 1), new merchants, unseen anomaly types.
* Precision at the real prevalence: the 0.50–0.72 figures are re-weighted estimates, not observed.
* The new surge realism: the injected new-card share now overshoots (−0.37 vs −0.11). Tuning it to the 4 real surge days would reuse test-window information, so it was left as is.

**Rejected by the data**
* Autoencoder signed-log / per-feature normalisation: lower CV PR-AUC (0.833 / 0.850 vs 0.863), not adopted.
* Over-dispersion 1.18: on the training window with ≥ 14 days of history it is 1.026. The audit's 1.18 included
  days with very short history (unreliable references). The NB option is kept but changes nothing measurable.

## 7. Open decision for the team (informed by test results – read the caveat)

On every evaluation set the **statistical engine alone** has the lowest false-positive rate and the best episode-F1
(real 1.000 vs 0.900; injected 0.939–0.940 vs 0.919), and the highest precision at the real prevalence
(0.75–1.00 vs 0.50–0.72). The pre-registered CV rule nevertheless picked L+A, because CV is 18.5% anomalous and
episode-F1 at that prevalence barely penalises false alarms; the audit had already flagged this prevalence
mismatch (AUDIT.md §2), but it was not part of the pre-registered rules.

Switching now would be a decision made after seeing the test results, so it cannot be validated on this test
set; the official hidden test would be its only judge. If the team prefers fewer false alarms (each costs an
analyst's time), the defensible way is to change the selection criterion for a stated business reason (for
example: maximise CV precision at the real prevalence subject to a recall floor), record it in the Decision Log
as post-hoc, and re-run `train.py`.

---

## 8. Round 2: slow-decline signal + early-stop feature (tested, NOT adopted)

Rules written before the run: `PREREGISTRATION.md` (round-2 addendum). Same data as the post-audit model ("v2"),
so CV is comparable too. Evidence: `audit/comparison_round2.json`, `audit/round2_trend_diagnosis.json`,
archived model and log in `audit/round2_rejected/`.

**What was tried.** (T) `sig_trend` in the statistical engine: last 7 days vs a reference 1–5 weeks earlier that
does not drift with the merchant, its own alert type "Steady decline in activity", explanation and lost-revenue
estimate. (H) ML feature `last_hour_early`. R1–R4 re-run unchanged: negative binomial, T_HIGH 3.0, C = 3,
autoencoder signed-log + normalised, and the parsimony rule picked **logistic regression alone** (six candidates tied).

**Adoption rule (CV): rejected.**

| condition | v2 | round 2 | |
|---|---|---|---|
| (a) episode-F1 ≥ v2 − 0.01 | 0.977 | 0.966 | fail |
| (b) FPR ≤ v2 + 0.5 pt | 0.52% | 0.00% | pass |
| (c) slow-decline recall improves | 0.30 | 0.25 | fail |

**Test (reported only, after the decision)** – the rejection was right:

| set | version | precision | recall | F1 | PR-AUC | ROC-AUC | FPR | ep. F1 | TP/FP/FN/TN |
|---|---|---|---|---|---|---|---|---|---|
| real | v2 | 0.931 | 0.871 | 0.900 | 0.926 | 0.988 | 0.56% | 0.900 | 27/2/4/352 |
| real | round 2 | 0.923 | 0.774 | 0.842 | 0.950 | 0.996 | 0.56% | 0.909 | 24/2/7/352 |
| injected | v2 | 0.964 | 0.724 | 0.827 | 0.905 | 0.915 | 1.19% | 0.919 | 160/6/61/499 |
| injected | round 2 | 0.956 | 0.688 | 0.800 | 0.916 | 0.935 | 1.39% | 0.905 | 152/7/69/498 |

Bootstrap (round 2 − v2): day F1 CV −0.036 [−0.067, −0.009], injected test −0.027 [−0.048, −0.007] – significantly
worse; real test −0.057 [−0.145, 0.000]. Ranking metrics (PR-AUC, ROC-AUC) were slightly higher, but at the chosen
operating point the model catches fewer anomaly days.

**Why the slow-decline signal failed** (statistical engine at the same T_HIGH, with vs without the signal):
slow-decline recall unchanged (CV 0.225 → 0.225, injected test 0.148 → 0.148), false alarms up (injected test
12 → 19, all 7 new ones typed TREND_DECLINE; real test 3 → 4). The injected declines last 5–8 days: by the time the
7-day total is clearly low, the existing drop signal already catches those days, while the new test fires on
normal merchants whose level drifts slowly. A useful detector of slow decline needs longer horizons than this
data allows (54 labelled days, 5–8-day episodes).

**Status.** The code stays in the repository, switched off (`train.py`: `USE_TREND = False`), as a documented
tried-and-rejected alternative; `USE_TREND = True` reproduces the round-2 model. The saved model is the post-audit
model, re-trained from the defaults and checked to be identical (section 9).

## 9. Final state (after round 2)

* Saved model = the post-audit model. `python train.py` with the default settings reproduces it exactly: every
  selection choice (T_HIGH 3.5, negative binomial φ = 1.026, C = 3, standard autoencoder, logistic + autoencoder
  equal weights, threshold 0.9495, 24 features) and every metric on CV, real test and injected test
  (`audit/reproduction_check.py`: PASSED).
* Regression checks: the pre-audit model and the post-audit model both reproduce their own results under the
  final code (`audit/regression_check.py`, `audit/compare_round2.py --regression-only`).
* The label-wipe check (no test label used by any selection) passed on the round-1 code; the selection code is
  unchanged since and the default run reproduces round 1's choices exactly. Re-run with `python tests/run_checks.py`.
