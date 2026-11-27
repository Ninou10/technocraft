# Decision Log

Format: **options considered → decision → evidence → what would change our mind.**
Entries D-01 to D-16 were written on 2026-11-27 from the work done on 26–27 Nov, before the first
commit. From now on, each new entry is committed when the decision is taken (git timestamps).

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
