# Pre-registered rules for the post-audit improvements

Written **before** running the improved pipeline. All choices use the CV window only
(Oct 03–13, injection v2). TEST (Oct 14–24) is read only for the final report and the
old-vs-new comparison. "Tie" = within 0.01 CV episode-F1 (about one CV episode).

## Fixes applied by design (not tuned)
* F1 Surge injection keeps the merchant's existing customers (no brand-new card tokens).
  Evidence: real surges `new_card_share_excess` −0.11 vs injected +0.14. The random-number stream
  is kept identical, so only the card tokens change.
* F2 Simulation bookkeeping for the network check: each injected scenario is judged in a copy of
  the real network where only that scenario's merchants are replaced (real merchants + the
  scenario's own virtual merchants). Evidence: `sig_network` was the top give-away feature (+2.34).
  Real data contains no virtual merchant, so scoring of real data is unchanged.
* F3 Remove `is_holiday` (constant) and `is_weekend` (references are already weekday-adjusted)
  from the ML features. The holiday guard still uses `is_holiday`.

## Choices made on CV
* R1 Statistical engine dispersion. φ is estimated on TRAIN-window real normal active days with at least
  14 days of history (Pearson dispersion against the reference). Candidates: Poisson (φ = 1) and
  negative binomial (φ̂), each with its own T_HIGH from {3.0 … 6.0} chosen on CV episode-F1.
  Keep NB if its CV episode-F1 ≥ Poisson's − 0.01 (it is the better-founded model); otherwise Poisson.
* R2 Logistic regression C ∈ {0.01, 0.03, 0.1, 0.3, 1, 3}: highest CV PR-AUC of the LR alone.
* R3 Autoencoder variants {standard input, signed-log input, signed-log + per-feature error
  normalisation}: highest CV PR-AUC of the AE alone; ties (< 0.005) → the simpler variant.
* R4 Fusion. Candidates (percentile ranks, threshold tuned on CV, holiday guard):
  S, L, A, S+L, S+A, L+A, S+L+A (equal weights), and W* (weights on a 0.1 simplex grid, best CV episode-F1).
  Rule: highest CV episode-F1; candidates within 0.01 of the best are tied; among tied, fewest free
  parameters (single < equal pair < equal triple < weighted), then highest CV PR-AUC.
  Majority voting is excluded (it gives no graded `anomaly_score`).

## Round 2 addendum (written before the round-2 run)
Baseline = the post-audit model, frozen in `audit/baseline_v2/`. The CV and test data are unchanged in this
round, so the CV comparison between the two versions is like-for-like.
* T  Slow-decline signal `sig_trend` in the statistical engine, its own episode family and type TREND_DECLINE.
  Parameters fixed a priori, not tuned: transactions over the last 7 days (today included) vs a reference =
  weekday-adjusted median level of the merchant's ACTIVE days 8–35 days ago (at least 14 of them); the day must
  itself be at least a 1-in-10 low day vs that reference (so a recovered merchant stops alerting), not a zero day
  (interruptions have their own signal) and not a public holiday. Same count model as R1.
* H  ML feature `last_hour_early` = how many hours earlier than usual (median of the previous 28 active days)
  the last payment of the day happened (0 on days without payments).
* R1–R4 are re-run unchanged.
* **Adoption rule (CV only):** keep the round-2 model if (a) CV episode-F1 ≥ baseline − 0.01, (b) CV false-positive
  rate on normal days ≤ baseline + 0.5 percentage point, and (c) CV recall on TREND_DECLINE days is higher than
  the baseline's. Otherwise revert to `audit/baseline_v2/`. TEST is only reported afterwards.

## Success criteria for the realism fixes (checked on the new data)
* The artifact-detector ROC-AUC does not increase, and `sig_network` is no longer the top give-away feature.
* The perturbation leakage test still shows 0 changes.
* Re-scoring the old model with the new code reproduces the old results exactly (regression check).
