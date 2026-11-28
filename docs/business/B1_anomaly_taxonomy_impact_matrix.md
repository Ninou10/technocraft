# B1 · Anomaly taxonomy and impact matrix

Which anomalies matter to SATIM, what each one means for operations, what a miss costs compared with a false
alarm, and where each of these choices lives in the product. Every number below comes from our data or our
engine (`ai_engine/outputs/`, run of 27 Nov 2026).

## 1. What we watch: types, meaning, who acts

| Type (sub-types) | What it means operationally | Payments lost? | Importance | Who acts, what first |
|---|---|---|---|---|
| INTERRUPTION (full day / several days) | the merchant takes no card payment at all | yes | 1.0 | acquiring bank: call the merchant, check terminal and connection |
| CHANNEL_OUTAGE (hit / reached) | one channel fails at several merchants the same day | yes | 0.9 | SATIM operations: check the channel (e-commerce gateway, POS switch, app) once for all merchants |
| SPIKE_DECLINED (all channels / one channel) | many more payments refused than usual | yes | 0.9 | acquiring bank: read the decline codes |
| DROP_VOLUME (sudden / sustained) | far fewer payments than the merchant's usual | yes | 0.8 | acquiring bank: check the terminal, check the merchant is still operating |
| PARTIAL_OUTAGE (stopped early / long silence) | payments stop during the day | yes | 0.8 | acquiring bank: find when the terminal stopped |
| CHANNEL_DECLINED | refusals concentrated on one channel | yes | 0.7 | acquiring bank: decline codes on that channel |
| SPIKE_AMOUNT (all payments higher / a few large) | amounts far above usual: price change or entry error | no (risk of overcharging) | 0.6 | confirm with the merchant |
| ATYPICAL_SURGE (with / without cancellations) | far more payments than usual | no | 0.5 | check for repeated postings or a terminal replaying payments |
| CHANNEL_DROP | one channel silent at one merchant | yes | 0.5 | check that channel's equipment |
| CANCELLATION_SPIKE, REFUND_SPIKE | many more reversals than usual | no | 0.4 | ask the merchant why |
| UNUSUAL_HOURS | payments at hours unusual for the shop type and for the merchant | no | 0.3 | watch; act only if it repeats |

Importance is a business choice, not learned: no data says how serious an anomaly was. It is set in
`TYPE_IMPORTANCE` (`ai_engine/models/statistical.py`).

## 2. A miss vs a false alarm

- **A false alarm** costs an analyst's time and, worse, trust: an operator who sees many false alerts stops reading
  them. The competition reflects this too: episode precision under 0.40 caps the detection score.
- **A miss** costs lost payments while nobody acts. On the official test, the 5 Nov e-commerce failure put about
  678,000 DZD of payments at risk in one day; MER-7175's 5-day stop about 277,000 DZD.
- **Our trade-off:** when choosing thresholds and rules, one false alarm counts as much as four missed anomaly days
  (`FALSE_ALARM_WEIGHT = 4`, `ai_engine/models/metrics.py`). Reason: the validation data is 18.5% anomalous while
  the real stream is closer to 2-5%, so each false alarm weighs about 4 times more in real use.
- **Result on the real labelled days:** 28 anomaly days caught, 0 false alarms, 3 missed (soft first days of drops).

## 3. Criticality: one 0-100 priority score (D-49, replaces the hand-set severity)

| Score | Level | Meaning | Learned or chosen |
|---|---|---|---|
| < 20 | none | normal day (how close it came to the line) | from the type's learned score |
| 20 (t1) | the line | anomaly or not | **learned** from the labels, per type (best CV cut) |
| 20-40 | LOW | anomaly; review in the daily batch | t2: quantile of the type's labelled anomalies |
| 40-60 | MEDIUM | check within the day | t3: quantile |
| 60-80 | HIGH | act today | t4: quantile |
| 80-100 | CRITICAL | act now | above t4 |

**How the score works:**
- **Inputs:** seven per day, with weights learned per type from the labels (all ≥ 0): how unusual the day is, the
  size of the problem, money involved, days so far, recurrence within 7 days, merchant size, and merchants affected.
- **Quantile schedule by seriousness:** serious types reach HIGH sooner (`BASE_SEVERITY` sets the schedule).
- **Map:** a smooth, strictly increasing curve takes the type's score through 20 / 40 / 60 / 80 at t1..t4.
- **Floor:** a flagged day never scores below 20.
- **Always 100:** an accepted contactless payment above 2,500 DZD, and a channel failing at ≥ 3 merchants the same day.
  The incident scores 100; each merchant inside keeps its own score.
- **Food:** a payment above 25,000 DZD scores 20 / 40 / 60 / 80 at 1x / 3x / 9x / 27x the limit.

Where: `ai_engine/models/priority.py` (`PriorityScorer`, `LEVEL_QUANTILES`, `ALWAYS_CRITICAL_TYPES`, `FOOD_STEPS`).
Learned values: `ai_engine/outputs/priority.json`.

## 4. Policy checks and rule anomalies

**Rule anomalies, ranked in the priority queue but never in the submission:**
- contactless payment above 2,500 DZD (R1, 100);
- food payment above 25,000 DZD (R2, by distance).

78 % of accepted contactless payments are above the cap in this data: to confirm with SATIM.

**Business rules shown on their page** (`ai_engine/models/rules.py`):
- payment recorded twice within 2 minutes (N10);
- declined payment retried (R4);
- zero or tiny amount (R5);
- amount above the category limit, Q3 + 6 IQR (R3);
- refunds above the day's sales (N9, HIGH).

## 5. Traceability: where each choice changed the product

| Choice in this document | Parameter | Screen |
|---|---|---|
| Types and sub-types, IDs of the team's list | `SIGNALS`, `anomaly_subtype()`, `models/catalog.py` | Anomalies list and anomaly page (ID, type, sub-type) |
| Who acts, what first | `FIRST_ACTION` (`platform/backend/app/pipeline.py`) | "What first": *Do first* line of each item |
| Importance per type | `BASE_SEVERITY` (quantile schedule of the priority score) | priority /100 on every anomaly |
| False alarm = 4 missed days | `FALSE_ALARM_WEIGHT` | which days are flagged at all (submission, Anomalies) |
| 0-100 priority and levels | `models/priority.py` | criticality badges, the order of every list |
| One incident per shared cause | `incident_id`; network incident = 100 | "What first" groups the 29 merchants of 5 Nov into one row |
| Policy checks and rule anomalies | `RULES`, `rule_anomalies` | "Business rules" page; rule items in the queue |

## 6. What would change these choices

- SATIM's own cost of a missed outage and of an analyst hour: would set the false-alarm weight with real money.
- Operators confirming or dismissing alerts in the platform: would let us learn t2-t4 (today only t1 is learned).
- The client confirming the 2,500 DZD contactless cap applies to this data: the rule would then count as an anomaly.
