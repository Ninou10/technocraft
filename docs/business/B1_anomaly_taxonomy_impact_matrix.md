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

## 3. Criticality: one 0-100 scale

| Score | Level | Meaning | Learned or chosen |
|---|---|---|---|
| 0-24 | NONE | normal day (how close it came to the line) | from the detection score |
| 25 | the line | anomaly or not | **learned** from the labels |
| 25-47 | LOW | anomaly | chosen |
| 47.5-62 | MEDIUM | anomaly | chosen |
| 62.5-81 | HIGH | anomaly | chosen |
| 81.25-100 | CRITICAL | act now | chosen |

Above the line the score combines trust (how sure we are) with the size of the problem x type importance, customers,
money at stake, merchant size, consecutive days, recurrence within 7 days and whether it is still going on.
Rules on top: an alert raised by the learned layers alone is at most MEDIUM; a failure shared by 10 or more merchants is
one CRITICAL incident (5 or more: HIGH), while each merchant inside keeps its own level.
Where: `SEVERITY_WEIGHTS`, `SEVERITY_LEVELS`, `NETWORK_CRITICAL_MERCHANTS` (`ai_engine/models/statistical.py`).

Official test, by episode: 3 CRITICAL, 5 HIGH, 9 MEDIUM, 21 LOW, plus the 5 Nov incident as one CRITICAL item
(before this change: 19 CRITICAL out of 32 episodes, which told an operator nothing).

## 4. Policy checks that are not anomalies

Shown to operators, never counted as anomalies in the submission (`ai_engine/models/rules.py`):
contactless payment above 2,500 DZD (CRITICAL; reported once as a network finding because 78% of accepted contactless
payments are above it in this data), payment recorded twice within 2 minutes, declined payment retried, zero or tiny
amount, amount above the category limit (Q3 + 6 IQR), refunds above the day's sales.

## 5. Traceability: where each choice changed the product

| Choice in this document | Parameter | Screen |
|---|---|---|
| Types and sub-types | `SIGNALS`, `anomaly_subtype()` | Anomalies list and anomaly page (type, sub-type) |
| Who acts, what first | `FIRST_ACTION` (`platform/backend/app/pipeline.py`) | "What first": *Do first* line of each incident |
| Importance per type | `TYPE_IMPORTANCE` | severity /100 on every anomaly, order of the "What first" queue |
| False alarm = 4 missed days | `FALSE_ALARM_WEIGHT` | which days are flagged at all (submission, Anomalies) |
| 0-100 scale and levels | `NONE_LINE`, `SEVERITY_LEVELS` | criticality badges, "Most critical first" sorting |
| Learned-layer alerts at most MEDIUM | `add_severity` | criticality badge of those alerts |
| One incident per shared cause | `incident_id`, `NETWORK_CRITICAL_MERCHANTS` | "What first" groups the 29 merchants of 5 Nov into one row |
| Policy checks apart from anomalies | `RULES` | "Business rules" page |

## 6. What would change these choices

- SATIM's own cost of a missed outage and of an analyst hour: would set the false-alarm weight with real money.
- Operators confirming or dismissing alerts in the platform: would let us learn the importance and the levels.
- The client confirming the 2,500 DZD contactless cap applies to this data: the rule would then count as an anomaly.
