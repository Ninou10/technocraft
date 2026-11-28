# Anomaly types: the reference list

> Version 1.1 · 2026-11-28 · reference document for the team and for the baseline optimizer's AI.
> 1.1: brought into `round3-engine`; adds the two rule anomalies (contactless cap, food limit), CHURN_RISK (planned),
> the name each type has in the code and its status (§2b), and the priority score that replaces §5 (§5).
>
>
> - **Combines:** the essential taxonomy (`docs/research/ANOMALY_TAXONOMY_V2.md`: 5 core + 9 additional types) and the teammate's **velocity feature** (`docs/test.txt`), which adds one new type and strengthens three core types.
> - **Result: 15 types** = the 5 spec types S1–S5 (fixed) + 10 additional types.
> - **Evidence tags:**
>     - MEASURED: by us, on the cleaned data, 2026-11-27;
>     - REPORTED: by the teammate in `test.txt`, not re-measured;
>     - as_of: from the current model run.
> - **Wording rule (spec):** names and explanations are neutral and operational. "Fraud" or any synonym never appears in the product.

---

## 1. Units: day, episode, incident

| Unit | Definition | Used for |
|---|---|---|
| **Merchant-day** | One merchant on one date. Each day's transactions are summarised into one row: counts, rates, amounts, channels, the time of the last payment, and the "normal" from the previous 28 days | The models and the submission (`merchant_id, date, is_anomaly, anomaly_score`) |
| **Episode** | Consecutive anomalous days of **one merchant** in **one anomaly family**. It continues while the next day is flagged or still clearly abnormal in the same direction, and closes when the merchant is back to normal | Type, impact in DZD, criticality, explanation; the spec's **episode precision** (< 0.40 caps the detection score) |
| **Incident** | Episodes from **several merchants** with one shared cause (≥ 3 merchants, same channel or same issuer group, same day) | Network CRITICAL, priority queue (extension E3), root cause (extension E4) |

**Transactions are not scored on their own** (the spec scores merchant-days). Some types still use individual transactions as **evidence**, and the platform lists those transactions in the anomaly's detail.

---

## 2. The 15 types at a glance

**Columns:**

- **Scope:** **T** = uses individual transactions as evidence · **M** = one merchant · **N** = several merchants.
- **Score:** "yes" = may set `is_anomaly` (it matches the official labels); "info" = shown to operators only.
- **Loss:** money lost, used by the criticality rule (§5).

| ID | Type | Family | What it detects | Scope | Score | Loss |
|---|---|---|---|---|---|---|
| **S1** | DROP_VOLUME | Volume | Sudden large drop in the number of payments | M | yes | yes |
| **S2** | ATYPICAL_SURGE / SPIKE_AMOUNT | Volume / amount | Unusual surge in volume (**velocity-enhanced**) or in amounts | M (+T) | yes | no |
| **S3** | SPIKE_DECLINED | Rejections | Abnormal rise in the decline rate | M | yes | yes |
| **S4** | INTERRUPTION / PARTIAL_OUTAGE | Interruption | No payment all day, or none since hour h | M (+T) | yes | yes |
| **S5** | (all types) | — | Everything is judged against the merchant's own history | — | — | — |
| N1 | SUSTAINED_DROP | Volume | Moderate drop lasting 3–10 days | M | yes | yes |
| N2 | LEVEL_SHIFT | Volume | A lasting change becomes the new normal (stops repeated alerts) | M | yes (fewer false alarms) | no |
| N3 | NEW_MERCHANT_PROFILE | Profile | New merchant far from its category's profile | M | yes | no |
| N4 | CHANNEL_SILENT | Channel | One channel stops at a merchant while the others work | M | info | yes |
| N5 | CHANNEL_REFUSING | Channel | Declines concentrated on one channel at a merchant | M | info | yes |
| N6 | NETWORK_CHANNEL_OUTAGE | Network | One channel failing at many merchants the same day | N | yes | yes |
| N7 | ISSUER_GROUP_ANOMALY | Network / root cause | Problem concentrated on one card-issuer group, or on all of them | M/N | root cause | yes |
| N8 | CANCELLATION_SPIKE | Reversals | Many more cancellations than usual | M (+T) | info | no |
| N9 | REFUND_SPIKE | Reversals | Many more refunds; HIGH when refunds exceed the day's sales | M (+T) | info | yes (net-negative day) |
| **N10** | **DOUBLE_CHARGE** *(new, from the velocity feature)* | Duplicate payment | The same card paid the same merchant again within 2 minutes | **T** | info | yes (customer overcharged) |
| **R1** | **CONTACTLESS_OVER_LIMIT** *(team rule)* | Policy / amount | An accepted Contactless / NFC payment above **2,500 DZD** | **T** | rule (always CRITICAL, 100) | yes |
| **R2** | **FOOD_AMOUNT_OVER_LIMIT** *(team rule)* | Policy / amount | An accepted Food & Dining payment above **25,000 DZD**; the further above, the more critical | **T** | rule (20-100 by distance) | no |
| **N11** | **CHURN_RISK** | Merchant life cycle | A merchant fading out or stopping for good (the end-of-life twin of N3) | M | info (watch list) | yes (lost volume) |
| — | UNUSUAL_HOURS *(in the code)* | Intraday | Payments at hours the shop type / the merchant never uses | M | yes | no |
| — | AMOUNT_DROP *(in the code)* | Amount | Typical payment far below normal | M | context only (D-14) | no |

**"rule" (R1, R2):** a policy check on single payments (`ai_engine/models/rules.py`). Each hit is its own anomaly in the
priority queue, but it is **never written to `y_pred_anomalies.csv`**: on the labelled days the contactless rule gives
12 true for 189 false days (Round 3 D-41), which would put the episode precision below the spec's 0.40 cap.

## 2b. Name in the code and status (`round3-engine`, 2026-11-28)

| ID | Name in this list | Name in the code | Status | To do |
|---|---|---|---|---|
| S1 | DROP_VOLUME | DROP_VOLUME (`sig_drop`) | detected | — |
| S2 | ATYPICAL_SURGE / SPIKE_AMOUNT | same (`sig_surge`, `sig_amount_high`) | detected; velocity score not in the engine | **add** velocity only if CV improves (pre-registered rule) |
| S3 | SPIKE_DECLINED | same (`sig_declined`) | detected | — |
| S4 | INTERRUPTION / PARTIAL_OUTAGE | same (`sig_interruption`, `sig_partial`, hour profiles) | detected | — |
| S5 | own history | every type | built in | — |
| N1 | SUSTAINED_DROP | sub-type of DROP_VOLUME (`anomaly_subtype`) | detected; a dedicated detector was rejected twice (D-22, D-35) | **identified**: shown as N1 SUSTAINED_DROP |
| N2 | LEVEL_SHIFT | — | not built | display "possible level shift" only (no labels to set when a change becomes normal) |
| N3 | NEW_MERCHANT_PROFILE | life cycle watch (`models/lifecycle.py`) | **added**, info only: < 14 days of history and typical payment x3 or /3 its category's, or channel mix 50% different | — |
| N4 | CHANNEL_SILENT | CHANNEL_DROP (`sig_channel_drop`) | detected; can set `is_anomaly` | **renamed on screen** (`models/catalog.py`); "info only" to decide on CV |
| N5 | CHANNEL_REFUSING | CHANNEL_DECLINED (`sig_channel_declined`) | detected; can set `is_anomaly` | **renamed on screen**; "info only" to decide on CV |
| N6 | NETWORK_CHANNEL_OUTAGE | CHANNEL_OUTAGE (count + pooled test, D-46) | detected, one incident | **renamed on screen** |
| N7 | ISSUER_GROUP_ANOMALY | incident root cause (`card_bin` groups, platform) | root cause | **identify** on the incident |
| N8 | CANCELLATION_SPIKE | same (`sig_cancelled`) | detected; can set `is_anomaly` | "info only" to decide on CV |
| N9 | REFUND_SPIKE | same (`sig_refunded`) + rule REFUNDS_ABOVE_SALES (HIGH, D-47) | detected | **identify** the HIGH case with the rule |
| N10 | DOUBLE_CHARGE | business rule DOUBLE_RECORD (`rules.py`, cleaning `dup_count`) | info | **renamed on screen** |
| R1 | CONTACTLESS_OVER_LIMIT | rule CONTACTLESS_CAP | **added**: anomaly in the queue, score 100 | — |
| R2 | FOOD_AMOUNT_OVER_LIMIT | rule FOOD_AMOUNT_LIMIT | **added**: anomaly in the queue, score by distance | — |
| N11 | CHURN_RISK | life cycle watch (`models/lifecycle.py`) | **added**, info only: last 14 days vs the 28 before, still falling: WATCH <= 75%, AT_RISK <= 50%, STOPPED = no payment for >= 7 days; value lost per day | — |
| R3 | CATEGORY_AMOUNT_SPIKE | rule CATEGORY_AMOUNT_SPIKE (category Q3 + 6 x IQR, D-42) | in the code, was missing from this list | **identified** |
| R4 | RETRY_AFTER_DECLINE | rule RETRY_DECLINED (same card retried within 10 min) | in the code, was missing from this list | **identified** |
| R5 | ZERO_OR_TINY_AMOUNT | rule ZERO_OR_TINY_AMOUNT (accepted 0 DZD / implausibly small) | in the code, was missing from this list | **identified** |
| X1 | UNUSUAL_HOURS | `sig_hours` (hour profiles) | detected, was missing from this list | **identified** |
| X2 | AMOUNT_DROP | context only (D-14) | in the code | **identified** |

**How names are kept:** the engine keeps its names (the trained models and the priority score are keyed on them);
`ai_engine/models/catalog.py` gives every detected anomaly and every rule hit its ID and name in this list
(`catalog_id`, `catalog_type`), which is what the platform shows.

**Sub-types (already in the code, shown on each anomaly):** INTERRUPTION -> MULTI_DAY_STOP / FULL_DAY_STOP ·
DROP_VOLUME -> SUSTAINED_DROP (N1) / SUDDEN_DROP · PARTIAL_OUTAGE -> STOPPED_EARLY / LONG_SILENCE ·
ATYPICAL_SURGE -> SURGE_WITH_CANCELLATIONS / VOLUME_SURGE · SPIKE_AMOUNT -> ALL_PAYMENTS_HIGHER / SOME_LARGE_PAYMENTS ·
SPIKE_DECLINED -> DECLINES_ONE_CHANNEL / DECLINES_ALL_CHANNELS · CHANNEL_OUTAGE -> NETWORK_INCIDENT_HIT / _REACHED.

**What the "info" types mean for the score:** N4, N5, N8, N9 and N10 are not in the official labels. Example: the 81 double-charge days in train are all labelled NORMAL (MEASURED). They appear in alerts and explanations, but **must not set `is_anomaly` on their own**, or they would add false alarms to the score.

---

## 3. The velocity feature (teammate's contribution, `docs/test.txt`)

**What it measures:** how many transactions a merchant receives in a short period, compared with **its own normal pace**.

**How it is computed:**

1. Remove duplicate rows, then sort by merchant and time.
2. For each transaction, count the merchant's earlier transactions in a look-back window (the current one is excluded).
3. Normal pace = median transactions per day over the previous weeks ÷ 1,440, giving a rate per minute. Past data only.
4. Expected count = rate × window length.
5. **Surprise score** = −log10 P(at least the observed count | Poisson with the expected count). 2 = a 1-in-100 event, 3 = 1-in-1,000, 5 = 1-in-100,000.

Using the surprise score instead of the raw count means busy merchants don't always look abnormal.

**The three versions and the types they feed:**

| Version | Window | What it catches | Feeds | Threshold | Result |
|---|---|---|---|---|---|
| Same-card count | 2 min, same card + same merchant | Double charges | **N10 DOUBLE_CHARGE** | ≥ 1 earlier payment | REPORTED: all 82 double charges, no false alarms. MEASURED: 83 pairs in train (82 same amount, all accepted, max gap 57 s, 81 merchant-days); 10 in test |
| Merchant score | 8 h, all cards | Surges: abnormal bursts of payment attempts | **S2** ATYPICAL_SURGE | surprise ≥ 4–5 | REPORTED: MER-4705 scored 5.1–9.4 on Oct 20–23. MEASURED: those 4 days are labelled ATYPICAL_SURGE |
| Daily count, high side | 1 day | Abnormally busy day | **S2** | surprise ≥ 3 | REPORTED: MER-4705's 4 days scored 8–14.5; highest normal day 3.2 |
| Daily count, low side | 1 day | Outage, suspension | **S1 / S4** | surprise ≥ 3 | REPORTED: MER-3964's 6 silent days scored 6.9. MEASURED: those days (Oct 18–23) are labelled INTERRUPTION |

**Pairing with the failure rate explains the cause** of an S2 surge:

- **high volume + many failures** → abnormal burst of attempts. REPORTED: MER-4705 had 21–35% failures vs ≈ 4% normally.
- **high volume + normal failures** → more likely a promotion or a busy day.

**Parameters and why:**

| Choice | Why |
|---|---|
| 2-minute window for the same card | A 30-second window missed retries that arrived up to 57 s later. 1–2 minutes caught all of them |
| 8-hour window for the merchant score | Detection kept improving up to 8 h. MER-4705 was a steady overload spread over the day, almost invisible at 2 minutes |
| Duplicates removed first | Otherwise duplicate rows look like same-card repeats |
| Normal pace from past data only | Including the anomalous period or future data would hide anomalies or leak information |
| Days with no transactions filled as zero | Otherwise outages are lost |
| No hourly baseline | Activity is spread evenly over the day (MEASURED: 3.8–4.5% per hour). Data with peak hours would need one |

**Limits:**

- The thresholds were tuned on **one confirmed case** (MER-4705). Revisit them on validation data with injected scenarios before treating them as final.
- The velocity feature is **not yet in our engine code** (`ai_engine/` has no velocity computation). It lives in the teammate's version.

---

## 4. Each type in detail

### S1 · DROP_VOLUME (spec, fixed)

- **Detects:** far fewer payments than the merchant's weekday-adjusted 28-day normal.
- **How:** negative-binomial lower tail (1-day and 3-day), plus the velocity daily low side.
- **Evidence:** 11 labelled days in train. All 4 current misses are drops (MEASURED).
- **Episode continuation helps:** MER-9151 Oct 18 and Oct 23 (40% and 61% of normal) sit inside an episode the model flags around them (MEASURED).

### S2 · ATYPICAL_SURGE / SPIKE_AMOUNT (spec, fixed)

- **Detects:** a surge in volume, or in amounts.
- **How:**
    - **Volume:** count upper tail, **plus the velocity merchant score (8 h) and daily score**.
    - **Amounts:** two subtypes in the explanation: *ticket inflation* (all payments bigger: rank test on log amounts vs the last 28 days) and *outsized payment* (a few payments above the merchant's p99).
- **Cause hint:** the failure rate during the surge (§3).
- **Evidence:** MER-4705, Oct 20–23 (labelled ATYPICAL_SURGE). Amount-spike recall 0.74 (as_of).

### S3 · SPIKE_DECLINED (spec, fixed)

- **Detects:** a decline rate far above the merchant's normal.
- **How:** binomial test, with the merchant rate shrunk toward the network rate (beta-binomial), because declines are rare (≈ 0.3/day per merchant).
- **Evidence:** 6 labelled days, recall 0.92 (as_of).

### S4 · INTERRUPTION / PARTIAL_OUTAGE (spec, fixed)

- **Detects:** no payment all day, or no payment since hour h.
- **How:** probability of a zero day; **exact partial-day test** P = (1 − g/24)^n, valid because payment times are uniform over 24 h (MEASURED: 3.8–4.5% per hour); velocity daily low side.
- **Evidence:** MER-3964, Oct 18–23 (6 zero days, labelled INTERRUPTION). Partial-outage recall 0.71 (as_of).

### S5 · Atypical vs own history (spec, fixed)

- Built into every type: each merchant is compared with its own previous 28 days, adjusted for the day of the week.
- Category peers are used while a merchant has < 14 days of history.
- Holidays are judged against the whole network.

### N1 · SUSTAINED_DROP

- **Detects:** a moderate drop (−30 to −60%) lasting 3–10 days with no single extreme day.
- **How:** CUSUM on log(observed / expected).
- **Why:** MER-8410 declined 63% → 56% → 41% → 16% of normal and was flagged only on the last day (MEASURED).
- **Risk:** a natural soft dip (MER-7422, labelled normal) looks similar. Tune on validation data.

### N2 · LEVEL_SHIFT

- **Detects:** a change lasting ≥ 7 days. The reference is re-based ("new normal") instead of alerting every day.
- **Why:** fewer repeated alerts. References were distorted after amount spikes in the audit (D-14).

### N3 · NEW_MERCHANT_PROFILE

- **Detects:** a merchant with < 14 days of history whose amounts or channel mix are far from its category's.
- **Why:** the test set has a new merchant, and the spec names new merchants as a blind spot. Categories differ strongly: Food ≤ 19k DZD vs Electronics ≤ 600k (MEASURED).

### N4 · CHANNEL_SILENT (info)

- **Detects:** one channel stops at a merchant while its other channels work.
- **Example:** MER-1494, Nov 6, POS 0 payments instead of ≈ 5.

### N5 · CHANNEL_REFUSING (info)

- **Detects:** declines concentrated on one channel at one merchant.
- **Example:** MER-3470, Oct 27, 6 of 10 declined, concentrated on contactless.

### N6 · NETWORK_CHANNEL_OUTAGE

- **Detects:** the same channel failing at many merchants on the same day.
- **How:** Stouffer combination of the per-merchant channel evidence (upgrade from counting merchants above 1-in-100).
- **Example:** Nov 5, e-commerce, 15 merchants. Recall 0.64 (as_of).

### N7 · ISSUER_GROUP_ANOMALY

- **Detects:** declines or drops concentrated on one card-issuer group: the first 6 digits of the masked card, 8 groups, used only as a group, never the card.
- **Root cause:** Nov 5 hit **all 8 groups** (e-commerce declines 33–54%, MEASURED), so the gateway/acquiring side is at fault, not one bank.

### N8 · CANCELLATION_SPIKE (info)

- **Detects:** many more cancellations than the merchant's usual.
- **Volume:** 1.8% of rows.

### N9 · REFUND_SPIKE (info)

- **Detects:** many more refunds than usual. **HIGH** when refunds + cancellations ≥ the day's sales.
- **Volume:** 1.9% of rows; the net-negative case happened once in 1,883 merchant-days (MEASURED).

### N10 · DOUBLE_CHARGE (info, new)

- **Detects:** the same card paying the same merchant again within 2 minutes, almost always for the same amount: a customer billed twice for one purchase.
- **How:** velocity same-card count ≥ 1 in 2 minutes. Shown with the two transactions (amount, time, channel; never the card number).
- **Evidence:** 83 cases in train, 10 in test (MEASURED). The days are labelled NORMAL, so it is operator information, not part of `is_anomaly`.
- **Action:** acquiring bank or merchant reverses the duplicate.

---

## 5. Criticality: LOW / MEDIUM / HIGH / CRITICAL

> **Replaced in `round3-engine` by the priority score** (`ai_engine/models/priority.py`, request
> `docs/business/PRIORITY_SCORE_REQUEST.md`, decision D-49). It is computed after detection and never changes it.
> - **Scale:** one 0-100 score per anomaly. LOW 20-40, MEDIUM 40-60, HIGH 60-80, CRITICAL 80-100.
> - **Learned types:** weights are learned per type from the labels. t1 is learned; t2-t4 are quantiles.
> - **Always 100:** R1 and the N6 incident.
> - **R2 (food):** 25,000 DZD = 20, 75,000 = 40, 225,000 = 60, 675,000 = 80 (x1 / x3 / x9 / x27 the limit), then towards 100.
> - **Queue:** one priority queue (score, merchants, money, recency) ranks every anomaly of every type.
>
> The rule below is the earlier design, kept for reference.

Computed per **episode** (and per incident), recomputed each day while the episode is open.

1. **Network incident** (N6 or N7 across ≥ 3 merchants) → **CRITICAL**, as one grouped incident.
2. **Expected loss** E = confidence × money lost (DZD) ÷ 76,600. 76,600 DZD is the median value of one merchant-day (MEASURED).
    - **Confidence:** 1.0 if the statistical engine confirms, 0.5 if only the ML models flag it.
    - **Money lost** applies only to the types with Loss = yes in §2: missing payments × usual ticket; declined value; for N10, the duplicated amount; for N9, refunds beyond sales.

    | E (days of business lost) | Level |
   |---|---|
    | < 0.5 | LOW |
    | 0.5–2 | MEDIUM |
    | 2–10 | HIGH |
    | ≥ 10 | CRITICAL |
3. **A loss lasting ≥ 3 days** → at least HIGH.
4. **No money lost** (S2 surge or amount, N2, N3, N8) → MEDIUM; HIGH if ≥ 3 days; never CRITICAL alone.
5. **ML-only** detection → at most MEDIUM, "to review".

Inside a level, incidents are ordered by E (the priority queue).

**Simulated on our 30 test episodes:**

- **Current code:** 20 CRITICAL / 4 HIGH / 4 MEDIUM / 2 LOW.
- **This rule:** 1 CRITICAL network incident (Nov 5) + 8 HIGH / 9 MEDIUM / 13 LOW per merchant episode.
- **Business choices** (validate with SATIM, record in the Decision Log): the band limits and the 76,600 DZD day value.

---

## 6. Types considered and not kept (summary)

| Not kept | Reason |
|---|---|
| Round-amount and below-threshold clusters, repeated card use (≥ 4 a day), card at many merchants, small-then-large remote, decline→retry, small-amount decline bursts, dormant reactivation | Never occur in our data (MEASURED) |
| Intraday burst (1-hour window) | Never fires: no merchant-hour reaches 1-in-1,000. The velocity 8-hour score covers surges better |
| Channel-mix shift, volatility shift, weekday break, ticket deflation, amount-shape change | Too noisy, or no measured signal at ≈ 12 payments/day |
| Category-wide, network volume and network approval shifts | Repeat N6, or belong to the forecast extension (E1) |
| Card-level profiles (amount outlier, spending spike, dormancy, unusual hour) | Cards look randomly assigned in this data, so these are noise |
| Device/IP/geo, ATM, settlement, switch logs, account-level financial-crime typologies | Not in the data, or not the switch's role: production roadmap |

**Correction to the earlier research files:** duplicate payments were marked "never occur" there. That was wrong. The identical-amount pairs we had counted (83) are exactly the double charges. The type is now **N10**.

---

## 7. Implementation status

| Item | Status |
|---|---|
| S1–S5, N4, N5, N6 (counting version), N8, N9 detection | In the engine (`ai_engine/models/statistical.py`) |
| Velocity feature: N10, the S2 merchant score, the S1/S4 daily score | Teammate's version; to merge into the engine |
| N1, N2, N3, N7, the S2 amount subtypes, the S4 exact test, the N6 Stouffer upgrade, episode continuation | Designed; to implement and validate on validation data (injected scenarios) |
| Criticality rule (§5) | Designed; replaces `BASE_SEVERITY` and the escalation in `add_impact` |
| "Info" types kept out of `is_anomaly` | Required (they are not in the labels) |

## 8. Related documents
| Document | Content |
|---|---|
| `docs/test.txt` | Velocity feature (teammate) |
| `docs/research/ANOMALY_TAXONOMY_V2.md` | Essential taxonomy, error analysis (§2b) |
| `docs/research/ANOMALY_TYPES_RESEARCH.md` | Sources and industry research |
| `docs/business/B1_anomaly_taxonomy_impact_matrix.md` | B1 deliverable (to update with this list and §5) |
| `docs/extensions/EXTENSIONS_HANDOFF.md` | Extensions (E1–E4) that use these types |
