# Decision Log

Format: **options considered → decision → evidence → what would change our mind.**
Entries D-01 to D-16 were written on 2026-11-27 from the work done on 26–27 Nov, before the first
commit. File paths in D-01 to D-16 refer to that first pipeline (git history, branch `pipeline-models`).
Entries D-17 to D-23 were written on 2026-11-27 during the work on `ai_engine/` and committed with it;
their evidence is in `audit/` (AUDIT.md, PREREGISTRATION.md, IMPROVEMENTS.md and the JSON results).

---

### D-01 · Unit of analysis: merchant-day
- **Options:** transaction level · merchant-hour · merchant-day.
- **Decision:** merchant-day.
- **Evidence:** labels and the submission template are per (merchant, date). Transactions are spread evenly
  over 24 h (no intraday rhythm to model). Hourly information is kept as features (longest silence, last hour).
- **Would change our mind:** labels or the client asking for intraday alerts.

### D-02 · Duplicates: exact + "hidden" duplicates
- **Options:** keep all · drop exact duplicates only · also merge same merchant + card + second.
- **Decision:** drop 153 exact duplicates and merge 9 hidden ones (same transaction, one copy missing a
  field), keeping the non-missing values of both copies. Done *before* imputing, so the copies are recognised.
- **Evidence:** one card cannot pay the same merchant twice in the same second. Duplicates inflate counts,
  which are the main signal.
- **Would change our mind:** the client confirming same-second retries are real separate attempts.

### D-03 · Invalid amounts (missing / zero / negative)
- **Options:** drop all · keep all and flag · drop only settled ones.
- **Decision (team rule):** drop Accepted/Refunded rows with an invalid amount (107 rows: money moved, so the
  record is impossible); keep Declined/Cancelled ones (3 rows) for volume and rejection rate, amount excluded.
- **Evidence:** refunds have positive amounts, so negatives are errors. At most 2 rows dropped per
  merchant-day; anomaly signatures unchanged after cleaning.
- **Would change our mind:** the client saying negative amounts are legitimate reversals.

### D-04 · Missing channel and category
- **Options:** random fill · most frequent · "Unknown" · drop rows.
- **Decision:** channel → `Unknown`; category → the merchant's own category (each merchant has exactly one).
- **Evidence:** the first cleaning pass filled channels at random, which created fake channel activity
  (e.g. Bank Transfer 17% of imputed rows vs 4% real). Channel is used to locate outages, so it must not be invented.
- **Would change our mind:** a reliable rule linking channel to another field.

### D-05 · Privacy: card numbers
- **Decision:** `masked_pan` → salted one-way `card_token` + `card_bin`, then deleted. Official CSVs are
  never committed (`.gitignore`). A validation rule checks no output contains a card number.
- **Evidence:** spec §4 forbids exposing masked card numbers; the tokens still allow distinct-card and
  new-customer features.

### D-06 · Outliers are flagged, not removed
- **Decision:** keep very large amounts (flag `amount_outlier`).
- **Evidence:** 37% of transactions on labelled SPIKE_AMOUNT days are outliers; removing them would erase the anomaly.

### D-07 · Probability model: Poisson / binomial
- **Options:** z-scores · ratios · Poisson / binomial tail probabilities.
- **Decision:** exact tail probabilities, evidence = −log10(P).
- **Evidence:** on normal days, daily counts have variance/mean = 1.02 (Poisson). With ~13 transactions a day,
  z-scores and ratios are unstable; probabilities stay meaningful and are explainable ("1 in 10,000 days").
- **Would change our mind:** overdispersion in new data (→ negative binomial).

### D-08 · Normal reference
- **Decision:** median of the merchant's previous 28 days, weekday-adjusted (Fri/Sat are about 30% busier);
  category peers for merchants with < 14 days of history; history starts at the first transaction.
- **Evidence:** the median resists past outages. A rehearsal with a simulated new merchant showed that
  counting pre-onboarding days as "quiet days" faked a surge, so the bug was fixed.

### D-09 · Multi-day evidence and episodes
- **Decision:** 3-day windows (active days only) for drops, consecutive empty days for interruptions,
  Fisher combination for partial outages. Episodes per signal family: open at T_HIGH, continue at T_LOW.
- **Evidence:** single-day rules miss 10 of the 31 real anomaly days (low-volume merchants). A busy day must
  not extend an outage, hence per-family episodes.

### D-10 · No look-ahead (leakage audit)
- **Found and fixed:** (1) network-wide rates used all days, including future ones, so they are now past-only,
  with a neutral prior and a 7-day burn-in; (2) episodes used tomorrow to flag today, so they are now
  causal: a later day never changes an earlier decision.
- **Evidence:** fixing (1) revealed 2 false alarms on Sep 2 that the leak had hidden (a 0% rate estimated
  from one day), which the prior and burn-in fixed. The causal mode costs day recall (some first days of
  episodes) but not episode recall.

### D-11 · Thresholds
- **Options:** fixed by multiple-testing logic · tuned on labels.
- **Decision:** T_LOW = 2 (1-in-100). T_HIGH tuned **on CV only** from {3 … 6}, giving 3.5 (the a-priori value
  4 = about 7,000 checks in the test period → < 1 false alarm expected).
- **Evidence:** CV threshold table in `reports/model_comparison.md`.

### D-12 · Public holidays
- **Decision:** on a holiday, volume is judged relative to the whole network's movement that day. Source:
  Law n° 63-278 (26 July 1963) as amended, Nov 1 = Revolution Day.
- **Evidence:** on Nov 1 the network did 266 transactions vs about 430 (−38%). Without the rule, dozens of false
  drops. The silence test was also made holiday-aware after a false partial outage on Nov 1.
- **Would change our mind:** the client saying holiday drops must be reported anyway.

### D-13 · Multi-merchant incidents count per merchant
- **Client question asked:** when one channel fails at many merchants the same day, is each affected
  merchant-day an anomaly? **Answer: yes.**
- **Decision:** a channel failing (≥ 1-in-100) at ≥ 3 merchants the same day → CHANNEL_OUTAGE for each one.
- **Evidence:** Nov 5: 63/148 E-commerce payments declined network-wide (43% vs about 5%), other channels normal.

### D-14 · Low amounts are context, not an alert
- **Decision:** the "amounts unusually low" signal only supports explanations.
- **Evidence:** after an amount spike, the inflated 28-day reference made later normal days look "too low"
  (false alarm found on injected data). Not one of SATIM's required signals S1–S5.

### D-15 · Anomaly injection (augmentation)
- **Why:** only 7 real episodes, all in the last 8 days; no multi-merchant or partial outage labelled.
- **Decision:** clone a real merchant as a virtual one (`SYN-…`), break consecutive days with strengths
  calibrated on the real episodes, label them. Real rows are never modified. Episodes are generated
  separately inside train / cv / test windows. Clones of one merchant count once in the network check.
- **Evidence:** injected signatures match real ones (e.g. surge ×3.9 vs ×3.8, declines 63% vs 62%);
  48 validation rules pass.
- **Would change our mind:** organizers forbidding training-time augmentation.

### D-16 · Model comparison and selection (60 / 20 / 20, chronological)
- **Options compared:** statistical engine, Isolation Forest, Logistic Regression, Random Forest,
  HistGradientBoosting, LightGBM, Hybrid (statistical + LightGBM).
- **Rule fixed in advance:** the best CV episode-F1 wins. CV result: Hybrid 0.899, Random Forest 0.898,
  statistical engine 0.886, a difference of about one episode (a statistical tie).
- **Observed afterwards:** on the real test split the statistical engine is best (F1 0.949, episode
  precision 1.0). On the official test the ML-based models flag Nov 1 holiday days (Hybrid 7, statistical
  engine 1), because no holiday exists in their training data (a blind spot documented before testing).
- **Open decision:** keep the CV winner (Hybrid) or apply a tie-break "on a CV tie, prefer the model that
  handles conditions absent from training". Choosing because of the test-split scores would be test-set
  selection and is excluded.

---

### D-17 · Feature selection by backward elimination
- **Options:** keep all 25 features · backward elimination per model (criterion: CV PR-AUC, smallest subset within 0.01 of the best).
- **Decision:** smaller subsets help every model; the autoencoder beats Isolation Forest on every metric and is kept as the unsupervised layer.
- **Evidence:** CV PR-AUC, all features → selected: logistic 0.91 → 0.93, autoencoder 0.83 → 0.91, Isolation Forest 0.73 → 0.88.
- **Would change our mind:** an unsupervised baseline that beats the autoencoder on CV.

### D-18 · Raw-count and plain-ratio features rejected
- **Options:** team feature set (raw counts, amounts, hours, category one-hot) · 7-day ratios of the same · probability-based signals.
- **Decision:** keep the merchant-normalised probability signals.
- **Evidence:** raw counts teach "which merchant is big": logistic real-test episode precision 0.36 (below the 0.40 cap). Plain ratios are too noisy at ~13 transactions a day: logistic CV PR-AUC 0.73 vs 0.91.
- **Would change our mind:** much higher daily volumes, where ratios become stable.

### D-19 · Injection v2
- **Options:** v1 (strengths calibrated on the real episodes) · v2 (wider random strengths, slow declines, compound failures, mild benign changes labelled normal).
- **Decision:** v2 for training.
- **Evidence:** models trained on v2 do better on sets they were not built for: logistic real-test F1 0.58 → 0.82, v1-injected episode-F1 0.76 → 0.81; autoencoder benign false alarms 3.4% → 0%.
- **Would change our mind:** organisers forbidding training-time augmentation (to confirm at the Client Desk).

### D-20 · Rank fusion instead of stacking
- **Options:** learned meta-model (stacking) · average of percentile ranks.
- **Decision:** rank fusion (each score → percentile vs its training distribution → weighted mean).
- **Evidence:** stacking overfit the few labels: real-test episode precision 0.42, just above the cap.
- **Would change our mind:** substantially more real labelled episodes.

### D-21 · Audit fixes and pre-registered selection
- **Decision:** surge injections use existing customers; each injected scenario is judged in its own copy of the real network; `is_holiday` / `is_weekend` removed from the ML features; count model, logistic C, autoencoder variant and fusion weights chosen on CV by rules written before the run (`audit/PREREGISTRATION.md`).
- **Evidence:** injection artifact detector AUC 0.63 → 0.51; leakage and "no test label used" tests pass; real-test predictions unchanged, injected-test differences within bootstrap noise. CV chose logistic + autoencoder (equal weights), negative binomial φ = 1.026, C = 3.
- **Would change our mind:** an evaluation set with more real anomalies showing a different winner.

### D-22 · Slow-decline signal rejected
- **Options:** add a 7-day vs 1–5-weeks-earlier test to the statistical engine (+ an early-stop feature) · keep the engine as is.
- **Decision:** rejected by the pre-registered adoption rule (CV episode-F1 0.966 < 0.967; slow-decline recall 0.30 → 0.25).
- **Evidence:** at the same threshold the signal found no extra slow declines (0.148 → 0.148) and added 7 false alarms; test results agreed (real F1 0.842 vs 0.900).
- **Would change our mind:** longer histories and longer decline episodes than the 54 labelled days allow.

### D-23 · Open: statistical engine alone vs ensemble
- **Options:** keep the CV-selected ensemble · submit the statistical engine alone.
- **Current decision:** ensemble (CV rule). On every evaluation set the statistical engine alone has fewer false alarms (real test 0 vs 2 days; injected FPR 0.2% vs 1.2%), but CV is 18% anomalous and barely penalises false alarms.
- **Would change our mind:** the business cost of a false alarm (B1 Impact Matrix) outweighing the ensemble's extra recall; such a switch would be recorded as post-hoc, since it was informed by test results.


---

Entries D-26 to D-36 were written on 2026-11-27 (round 3). Rules fixed before the run are in
`audit/PREREGISTRATION.md` (round 3 addendum); measured results in `audit/round3_ablation.csv`,
`audit/round3_dedup.json` and `outputs/results.json`. The CV and injected sets were regenerated in this round
(the new cleaning changes the random draws of the injection), so CV numbers are compared inside this round only;
the like-for-like comparison across rounds is the real labelled test (Oct 14-24).

### D-26 · Near duplicates are one payment
- **Options:** keep them · merge exact copies only (before) · merge same merchant + card + amount + status a few seconds apart.
- **Decision:** merge when 120 s apart or less (channel equal or missing); keep `dup_count`; list them with the
  business rule DOUBLE_RECORD (possible double debit) instead of hiding them.
- **Evidence:** same-amount pairs of one card at one merchant exist only 15-55 s apart (82 in train, 8 in test) and
  never between 60 s and 54 days; about 0.9 such pairs expected by chance; none on a labelled anomaly day.
- **Would change our mind:** the client saying both records were debited (then it is an operational alert, not a merge).

### D-27 · Negative amounts fixed, zero / missing amounts kept for counts (replaces part of D-03)
- **Options:** drop settled rows with an invalid amount (D-03) · fix signs and keep every payment event.
- **Decision:** a negative amount is a sign error, made positive (35 train / 8 test); a zero or missing amount keeps
  its row for counts and rates, the amount is left out of amount statistics (75 / 33). Near-zero amounts are flagged.
- **Evidence:** the absolute values fall in the merchant's usual range; the record still proves a payment attempt;
  real labelled test unchanged (28 / 0 / 3).
- **Would change our mind:** the client saying negative amounts are reversals.

### D-28 · Amount spikes also tested on the size of the shift
- **Options:** share above the usual 75th percentile (before) · + test on the mean log-distance to the usual level ·
  category Q3 + 1.5 IQR per payment (team proposal).
- **Decision:** both tests in the same signal (the stronger one counts); spread scaled by 1.09, measured on
  TRAIN-window normal days. The category rule is not used: inside one category the spread is wide (Electronics
  P25 16k vs P75 44k DZD), so it flags expensive merchants every day and misses spikes at cheap ones.
- **Evidence (same tables, statistical engine):** +5 caught days on CV, +6 on the injected test, 0 new false alarm;
  SPIKE_AMOUNT recall 0.73 -> 0.94. Official test: MER-1247 26 Oct (x7.6 on 2 payments) is now caught.

### D-29 · Holidays judged against the merchant's own category
- **Decision:** on a holiday (or an unlisted network-wide quiet day) the expected activity is scaled by what the
  merchant's category did that day (leave-one-out, pulled towards the network for small categories), for total and
  per-channel counts. Fixed-date holidays now hold every year.
- **Evidence:** 1 Nov: Retail 31%, Electronics 37%, Healthcare 55%, Groceries 59%, Digital 76%, Travel 79%, Food 96%
  of a usual day, network 62%. The network factor gave a false CHANNEL_DROP at MER-5446 (Retail): removed.
  No unlisted quiet day found in the data.

### D-30 · A network-wide failure includes every merchant it reached
- **Decision:** when a confirmed incident (3 or more merchants, evidence 4 or more) leaves the rest of the network still
  abnormal on that channel (evidence 3 or more), every merchant with a declined payment on that channel joins it.
- **Evidence:** 5 Nov: the merchants already flagged had 43 of 70 e-commerce payments declined; the others still had
  20 of 78 (26%, usually about 4%, a 1-in-10^10 event). 14 merchants added, one incident id.
- **Risk:** if the hidden labels only count merchants with a clear local failure, these are 14 false single-day
  episodes; episode precision would stay above 0.5 by our estimate.
- **Would change our mind:** the client saying only clearly hit merchants count.

### D-31 · Decision layer + trap layer (resolves D-23)
- **Options:** fused score above a threshold (before) · statistical engine alone · statistical engine as backbone, the
  learned layers open an episode only with some statistical evidence and continue an open one.
- **Rule fixed before the run:** CV episode-F1 with each false alarm weighted x4 (CV is 18.5% anomalous, the
  official test about 5%).
- **Post-hoc refinement (recorded as such):** after reading the official test flags (no labels) we saw the learned
  layers continue a 5 Nov e-commerce episode with an unrelated POS dip on 6 Nov. Rule added: a continuation needs the
  same kind of problem as the day before, and for a network problem the same channel. It removes 3 flags on 6 Nov and
  changes no real-test result.
- **Evidence (same round-3 data):** CV episode-F1 with false alarms x4: layered 0.895, old rule 0.863, statistical
  engine alone 0.885. Real labelled test: layered 28 caught / 0 false / 3 missed days (episode precision 1.0), old rule
  28 / 2 / 3 (0.80). Injected test: layered 182 / 0 / 76, old rule 194 / 2 / 64. Official test: 5 single-day alerts
  raised by the learned layers alone are withdrawn (MER-1000 27 Oct, MER-5693 12 Nov, MER-6434 5 Nov, MER-8904 28 Oct,
  MER-9151 11 Nov) and MER-3470 25 Oct (the labelled 24 Oct episode going on) is added. Cost: CV episode recall
  0.89 -> 0.81 (injected episodes that only the learned layers saw, on a single day).

### D-32 · Fusion weights chosen for ranking
- **Decision:** the plain combination with the best CV PR-AUC: statistical + logistic (0.899), instead of the CV
  episode-F1 winner of the weight grid. The 0.1 grid on two free weights is dropped (it tuned weights on about 40
  CV episodes). The autoencoder stays as a feature-level explainer (top unusual features).

### D-33 · Severity 0-100, taxonomy leaves, one incident per shared cause (replaces the +1 / +1 criticality)
- **Decision:** severity = 40% how far past the alert threshold + 25% consecutive days + 10% recurrence within 7 days
  + 25% money at stake (log scale 10k -> 10M DZD); cut-offs per type, payment-loss types escalate sooner; alerts from
  the learned layers alone capped at MEDIUM; one incident id per shared cause, with its own criticality.
- **Evidence:** official test, by episode: before 19 CRITICAL of 32; now the CRITICAL items are the 3 multi-day
  interruptions and the 29-merchant e-commerce incident.

### D-34 · Trap layer as a named, logged step
- **Decision:** models/traps.py with four sub-layers (data, reference, decision, output); vetoes are logged in
  `trap_veto`, checks are written into every explanation ("Checked: ...").

### D-35 · Slow-drop scan rejected (round 3)
- **Evidence:** 4-7 day windows added 2 false days and 1 false episode on CV, TREND_DECLINE recall unchanged (0.24):
  rejected by the pre-registered rule; code kept, switched off (`OPTIONS["scan_drop"]`).

### D-36 · Contactless cap is a business rule, not an anomaly
- **Evidence:** 80% (train) and 78% (test) of accepted contactless payments are above 2,500 DZD; 53% of normal
  merchant-days have at least one. As an anomaly it would flag about half of all days. It is reported once as a
  network finding, and per merchant-day in rule_alerts.csv.

### D-37 · Two intraday layers (team proposal)
- **Decision:** layer 1 = 24 hourly weights per shop category, learned from the previous 28 days; layer 2 = the
  merchant's own hourly weights, pulled towards its category when it has few payments. The longest silence of the
  day is weighted by how busy those hours usually are, and the day's shape is tested in 4 blocks of 6 hours. A day
  is unusual only if both layers agree. New type UNUSUAL_HOURS (LOW importance).
- **Evidence:** the learned weights are 2.8-5.5% per hour in every category (no daily rhythm in this data), so the
  layers change little here: CV episode-F1 (x4) unchanged, no new false day on the real labels, 1 new LOW flag on the
  official test (MER-9398, 31 Oct). Kept for real SATIM data, where hours matter (nights, Friday midday, Ramadan).

### D-38 · Severity rebuilt from business factors (replaces D-33's formula)
- **Options:** sum of 4 parts (D-33) · sum capped at 100 (team idea: weights summing to 150) · soft cap.
- **Decision:** severity = trust x (1 - product of (1 - ceiling x part)). Parts: size of the problem x type
  importance, customers / money / merchant size, consecutive days, recurrence, still going on the last day. Trust =
  0.5 + 0.5 x evidence curve, lowered on holidays, for new merchants and for learned-layer-only alerts. Breadth counts
  once, on the incident, not on each member. One set of cut-offs (MEDIUM 30, HIGH 50, CRITICAL 75).
- **Evidence:** the hard cap tied 5 cases at 100 and lost the order operators need; the soft cap keeps them apart
  (90, 88, 87 ...). Official test, by episode: 3 CRITICAL, 5 HIGH, 10 MEDIUM, 20 LOW; the 5 Nov incident is one
  CRITICAL item while each of its 29 merchants (2-3 failed payments each) stays LOW.
- **Would change our mind:** pairwise "which alert first" choices from the team or operators (learn the ceilings).

### D-39 · One alert level per anomaly family, chosen with a weighted cost
- **Options:** one shared level (3.5) · one level per family.
- **Decision:** network 3.0, every other family 3.5.
- **Evidence:** try-and-score on CV (audit/bruteforce_levels.py), then a weighted cost (audit/weighted_bruteforce.py):
  missed episodes and days weighted by type importance, false alarms weighted 2 / 4 / 8, 18 weight settings in all.
  "network 3.0" is the best configuration in all 18 (regret 0): CV missed episodes 13 -> 11, no new false alarm, real
  labelled test unchanged. Lowering the activity-down level to 3.0 adds 2 false days on the real labels.
- **Note:** type importance measured from the data (DZD at stake) ranks amount spikes first and channel outages last,
  because the measured amounts are those of our injections. Business importance stays a team decision (B1).

### D-40 · Nine extra inputs for the learned layer
- **Decision:** add surprise_amount_mag, prev_surprise_max (how unusual yesterday was), count_ratio_7d, cards_ratio
  (customers vs usual), dq_share, net_share_merchants_declined, net_channel_incident_max, cat_day_factor, net_day_factor.
- **Evidence (rule written before the run):** logistic CV PR-AUC 0.882 -> 0.898; CV episode-F1 (x4) 0.895 -> 0.923
  (episodes caught 81% -> 86%); real labelled test unchanged (28 / 0 / 3); the 61 flags of the official test unchanged.

### D-41 · Contactless cap: applied as a switch, not in the default submission
- **Evidence:** the team rule (accepted Contactless / NFC payment above 2,500 DZD) fires on 1,914 accepted payments in
  the training file (2,046 with every status) and on 358 of 711 test merchant-days. On the real labelled days it
  catches 12 anomaly days for 189 false ones (episode precision 0.07, the cap is 0.40).
- **Decision:** `run.py --apply-contactless-rule --submission outputs/y_pred_anomalies_with_contactless_rule.csv` writes
  the variant; it is kept in `outputs/` (399 flags), apart from the submitted `y_pred_anomalies.csv` (61 flags). The rule always appears as CRITICAL operator alerts.
- **Would change our mind:** the client confirming the cap applies to this data.

### D-42 · Team category amount rule, widened
- **Decision:** payment above its category's Q3 + 6 x IQR (proposal: 1.5), with ISOLATED / REPEATED_WARNING / RECURRING
  over 7 days, as an operator rule.
- **Evidence:** on the labelled period x3 fires on 16.6% of merchant-days, x6 on 2.2% (4 of 4 labelled amount-spike
  days), x10 on 0.4% (2 of 4).

### D-43 · Soft days inside and before episodes: tested, rejected
- **Options:** A, continue an open drop while the last 3 days are still clearly low · B, once an episode is confirmed,
  date its start back over 1-2 earlier days that were already unusual · keep the engine as it is.
- **Decision:** keep the engine as it is (both switches off; code kept: `OPTIONS["drop_continuation"]`,
  decision key `backfill_days`).
- **Evidence (rule written before the run, audit/round3d_*.json):** A: CV 162 caught / 4 false -> 162 / 7, nothing
  more caught on CV (rejected). B (2 days, evidence >= 1): CV 185 / 8, real labels 31 / 1 / 0 (one new false day,
  rejected). B with its strength chosen on CV only (2 days, evidence >= 1.5): CV 183 / 6, real labels 29 / 1 / 2,
  injected test day F1 x4 0.830 -> 0.826 (rejected). The 3 real days still missed (MER-8410 22-23 Oct, MER-9151
  23 Oct) are 1-in-7 to 1-in-125 days on their own: catching them costs false alarms elsewhere.
- **Would change our mind:** labels that mark soft first days differently, or more real episodes to tune on.

### D-44 · One 0-100 scale for every merchant-day; only the anomaly line is learned
- **Decision:** 0-24 NONE (normal day; how close it came to the line, from the detection score), 25 = the anomaly
  line, 25-100 LOW / MEDIUM / HIGH / CRITICAL (from 25, 47.5, 62.5, 81.25).
- **Why:** the labels only say anomaly or not, so the only boundary that can be learned is the line itself, which
  is the detection decision (models, levels and decision rule, all chosen on labels). The ladder above the line
  orders anomalies by business factors (type importance, size, duration, money, merchant size, recurrence, still
  going), chosen and written down, not learned: no data says how serious an anomaly was.
- **Evidence:** normal days score 4-23, anomalies 29-90 on the official test; levels and the submission unchanged.
- **Would change our mind:** severity labels from operators or pairwise "which first" choices from the team.

### D-45 · Platform: incident queue, root cause, business rules, severity and checks on screen
- **Decision:** new pages "What first" (incidents in triage order, with "Do first" and the root cause) and
  "Business rules" (network findings + rule alerts); the anomaly page shows severity /100, sub-type, recurrence,
  incident link and the trap checks. Data tables are rebuilt automatically when the engine adds columns.
- **Evidence:** official test: the 5 Nov incident is first (29 merchants, CRITICAL); root cause computed live: "43% of
  E-commerce payments declined vs 3% on the other channels; 8 of 8 card issuer groups affected, so not one bank's
  cards; 7 categories". Platform tests 41 -> 44 (incident queue, rules kept apart, severity and checks), all pass.

### D-46 · Pooled network test (N6 of the team's anomaly list)
- **Options:** count merchants that fail on their own (>= 3 at 1-in-100, before) · Stouffer over all merchants of the
  channel · combine only the k most affected (k = 3..8).
- **Decision:** the k most affected. Plain Stouffer averages over about 30 merchants, so 4-8 failing ones are diluted.
  Threshold 6.0 = highest value on normal TRAIN-window days (5.54) + 0.5.
- **Evidence (audit/round3f_pooled_network.json):** injected channel outages caught 45% -> 85%; CV episodes caught
  85.7% -> 92.1%; injected test 88.2% -> 95.6%; false alarms unchanged (CV 4 days, injected test 0); real labelled
  test unchanged (28 / 0 / 3). On the official test, 5 Nov scores 12.5; the next highest day (12 Nov, e-commerce low
  at 13 merchants) scores 5.76, under the threshold.
- **Would change our mind:** a normal day above 6.0 in new data (then recalibrate on that data's normal days).

### D-47 · Refunds above the day's sales (N9), operator rule
- **Decision:** a merchant-day whose refunds + cancellations are worth more than its accepted sales gets a HIGH
  operator alert (never in the submission).
- **Evidence:** 1 day in the training file (MER-1988, 3 Oct), 0 in the test file.

### D-48 · Ranking of the soft edges of episodes
- **Decision:** an unflagged day within 2 days of a flagged day of the same merchant, with the same kind of problem
  (same signal family, evidence >= 1.0), ranks above the other unflagged days (0.25-0.5 instead of 0-0.25).
  No flag changes, so precision and the 0.40 cap are untouched.
- **Evidence (audit/round3g_ranking_edges.json):** PR-AUC CV 0.912 -> 0.916, real labelled window 0.951 -> 0.999,
  injected test 0.950 -> 0.958.
- **Not adopted yet:** clean reference (abnormal days left out of the merchant's normal, CLEAN_REFERENCE): built,
  switched off, not measured.

### D-49 · Priority score (0-100) learned per type, computed after detection (replaces D-38 / D-44's hand-set severity)
- **Request:** `docs/business/PRIORITY_SCORE_REQUEST.md`.
- **Options:** keep D-38's hand-set soft-OR with chosen ceilings and cut-offs · learn the weights from the labels.
- **Decision:** `models/priority.py`, run on the detection output (`run.py`, platform `pipeline.py`).
  It rewrites `severity_score`, `criticality`, `incident_severity` and `incident_criticality`, never `is_anomaly` or `anomaly_score`.
  - **Parameters**: D-38's inputs, defined on every merchant-day: strength, size, money, duration, recurrence, merchant size, spread. "Ongoing" is left out because it depends on where the file ends.
  - **Weights and t1**: weights ≥ 0 come from a class-balanced logistic regression on the train labels, per type. t1 is the best-F1 cut on CV.
  - **t2-t4**: quantiles of the type's labelled anomalies, with the schedule set by `BASE_SEVERITY`. Types with too few anomalies or normal days use the all-types model.
  - **f**: a monotone cubic Hermite curve through 20 / 40 / 60 / 80 with exponential tails. A flagged day scores max(20, f(x)); a normal day scores min(f(x), 19.9).
  - **Always 100**: CONTACTLESS_CAP (accepted NFC payment > 2,500 DZD), and the CHANNEL_OUTAGE incident. Members keep their own score; `OUTAGE_MEMBERS_ALWAYS_100` switches that.
  - **Queue**: one priority queue (score, merchants, money, recency) gives the episode and incident ranks.
  - **Dropped**: D-38's "learned-layer-only alerts capped at MEDIUM". Signal strength is now a learned input instead.
- **Evidence:** on the official test file, round-3 outputs before and after agree on every detection column (711 days, 61 flagged, 38 episodes), and `y_pred_anomalies.csv` is identical.
  Check 5a: the flags don't move with scrambled weights. Check 5e: wiping the test labels changes no learned value. Platform tests pass.
- **Known issue (as D-41):** the contactless cap makes 20 of the 61 flagged test days score 100. Most accepted NFC payments in this data are above 2,500 DZD.
- **Would change our mind:** labelled criticality levels (then t2-t4 can be learned too), or the client confirming a different contactless cap.

### D-50 · Rule anomalies: contactless cap and food limit, ranked in the priority queue
- **Request:** `docs/business/PRIORITY_SCORE_REQUEST.md` §3, `docs/anomaly_types/README.md` R1 / R2.
- **Decision:**
  - **R1 CONTACTLESS_OVER_LIMIT** (rule CONTACTLESS_CAP): an accepted NFC payment above 2,500 DZD scores 100 (CRITICAL).
  - **R2 FOOD_AMOUNT_OVER_LIMIT** (new rule FOOD_AMOUNT_LIMIT): an accepted Food & Dining payment above 25,000 DZD scores `food_limit_score`.
    It uses the same smooth curve on log2(amount / 25,000), with x1 / x3 / x9 / x27 the limit giving 20 / 40 / 60 / 80. That's a ratio, chosen rather than fitted.
  - **In the queue:** a hit on a day the detector did not flag is its own merchant-day item. A hit on a flagged day raises that day's own score instead.
  - **Never** in `y_pred_anomalies.csv` (D-41).
- **Evidence:**
  - Submission and detection columns are unchanged.
  - Food above 25,000 DZD: 1 payment in X_train (largest food payment 26,593 DZD), 0 in X_test.
  - Contactless: 338 of the official test file's unflagged merchant-days become CRITICAL items.
- **Known issue:** those 338 items at 100 sit above every learned anomaly below 100; a 5-day interruption (96.9) ranks 343rd of 349.
  The team chose one item per merchant-day; the alternative is one network-wide item.
- **Would change our mind:** the client confirming a different contactless cap, or a food limit per sub-category.

### D-51 · The team's anomaly list in the code: IDs, display names, life cycle watch
- **Decision:**
  - **IDs and names:** `models/catalog.py` gives every detected anomaly and rule hit its ID and name in `docs/anomaly_types/README.md`.
    - **Display renames:** N4 CHANNEL_SILENT, N5 CHANNEL_REFUSING, N6 NETWORK_CHANNEL_OUTAGE, N10 DOUBLE_CHARGE.
    - **Identified:** N1 SUSTAINED_DROP, and R3-R5 / X1-X2, which were in the code but missing from the list.
    - **Engine names are kept**, because the trained models and the priority score are keyed on them.
  - **Life cycle watch:** `models/lifecycle.py` adds N3 NEW_MERCHANT_PROFILE and N11 CHURN_RISK as a merchant watch list, info only.
    Its cut-offs are chosen business values, written in the module, not fitted. These are week-scale trends, and day-level slow-decline detectors were rejected twice (D-22, D-35).
- **Evidence:** submission and detection columns are unchanged.
  - Official test: 1 merchant on the watch list (MER-6434 at 55% of its earlier level).
  - Team file test4 (not used to set anything): MER-9509, the planted slow decline that the day detector misses, is flagged, plus MER-9510 (intermittent outage).
  - test2: no merchant.
- **Would change our mind:** labelled churn cases (then the cut-offs can be checked on CV).

### D-52 · Look ahead: 7-day forecast with almost nothing fitted (spec E1)
- **Options:** a learned model per merchant (gradient boosting, lags) · classical time-series model per merchant ·
  usual level x shared weekday factor x holiday factor.
- **Decision:** the last one (`platform/backend/app/forecast.py`).
  - **Level:** the merchant's last 28 normal days, de-seasonalised; anomaly days and public holidays left out, so an
    outage does not drag the forecast down.
  - **Weekday factor:** per category (about 40 observations per weekday instead of 8 per merchant), shrunk towards the
    network factor with weight 20, normalised to a mean of 1.
  - **Holiday factor:** measured on past holidays (1 Nov: x0.60), else the engine's assumed 0.75, and the page says which.
  - **Range:** 80%, from standardised backtest residuals; coverage measured on origins not used to set it.
- **Why:** 74 days and about 12 payments per merchant-day; a flexible model would fit noise. About one number per
  merchant cannot overfit, and it is the same "usual level" idea the detection uses.
- **Evidence (rolling origin, 46 origins, 7 days ahead, past data only, outage days not scored):**
  - payments WAPE: network 4.9% (same weekday last week 7.4%, last 7 days average 8.0%), per merchant 23.3% (34.7% / 27.3%);
  - accepted value WAPE: network 9.7% (13.4% / 12.0%), per merchant 29.9% (44.4% / 33.8%);
  - 80% range coverage on held-out origins: 76% per merchant, 88% network.
- **Would change our mind:** a simple baseline beating it on new data (then show the baseline), more holidays in the
  history (then a holiday factor per category), coverage drifting far from 80%.

### D-53 · Payment channels radar: rarity of each channel's share of accepted payments (Adnane)
- **Options:** channel volumes per day · channel share of all attempted payments · channel share of the day's
  ACCEPTED payments, judged against its usual share.
- **Decision:** the last one (`platform/backend/app/channels.py`, page `/channels`).
  - **Accepted, not attempted:** during the 5 Nov outage customers kept trying e-commerce; attempts hid it, the accepted
    share shows it (23% vs 34% usually).
  - **Rarity:** -log10 p of a robust z-score of the share against the other days (the engine's scale).
  - **Scale:** radius = 1 - 10^(-rarity / 3.5): the engine's alert level lands exactly on the 0.9 ring and 1.0 is never
    reached; an engine network incident on a channel is drawn on the ring at least, with its id.
  - **Categories with fewer than 3 merchants are merged into "Other"**, so no single merchant is identifiable.
- **Evidence (official data, last 14 days):** the only channel-day on the ring is e-commerce on 5 Nov
  (INC-2026-11-05-ECOM); the 1 Nov holiday moves every channel together and stays inside; POS carries 33% of the
  accepted value, Mobile app +8% week on week, e-commerce has the lowest acceptance (91% vs 93% network).
- **Would change our mind:** operators finding the volume view more useful than the rarity view; a channel whose share
  legitimately shifts for good (then a rolling usual share instead of the whole period).

### D-54 · A data switch archives operator actions instead of deleting them (Adnane)
- **Options:** keep everything (old statuses would appear on the new data) · delete the previous data's statuses
  (before) · archive them.
- **Decision:** archive (`RecommendationAction.archived`). Reports and acknowledgement clocks are still removed;
  operator statuses are flagged archived: the screens read archived = 0 only, `smart_recs.action_stats` reads every row.
- **Why:** deleting lost the audit of who acknowledged or closed what, and what the recommendation layer had learned
  about which action works for which cause.
- **Evidence:** `tests/test_active_data.py`: after a switch the old status is not shown, the row is still there with
  archived = 1, and the learned statistics still count it.
- **Would change our mind:** a retention rule from SATIM (then purge archived rows after that period).
