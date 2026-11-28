# Business interpretation: what the platform means for SATIM (B2 · B3 · B4)

> Author: anis (with Claude) · 2026-11-28 · branch `round3-priority`, to be merged into `merge-r3-main`.
> - **Covers:** spec §5 deliverables B2 (users and decisions), B3 (value case) and B4 (explanation standard), plus a
>   guide to reading the priority queue. B1 (taxonomy and impact matrix) is `B1_anomaly_taxonomy_impact_matrix.md`,
>   and the full type list is `docs/anomaly_types/README.md`.
> - **Tags:** MEASURED = computed by our engine on the official files (`ai_engine/outputs/`, run of 28 Nov 2026).
>   ASSUMED = a business assumption to confirm with SATIM.
> - **Traceability:** every section ends with the screen, rule or parameter it set (spec: a document that changed
>   nothing scores zero).
> - **Wording:** operational events only; nothing here is about, labelled as, or worded as fraud.

## 1. What the platform does, in one paragraph

Every day, for every merchant, the platform compares card activity with that merchant's own usual level (its
previous 28 days, adjusted for the day of the week). It flags what is clearly abnormal: no payments, a sharp drop,
a wave of refusals, a channel failing at many merchants at once, unusual amounts.

It then answers the operator's real question, **"what do I handle first?"** Every anomaly gets a **priority from 0
to 100**, a level (LOW / MEDIUM / HIGH / CRITICAL), the **money at stake** and a plain-language explanation. All
anomalies of all types sit in **one ranked queue**.

## 2. How to read the priority queue

**The score (0-100).** One scale for every anomaly type, so a refund wave and an outage can be compared.

| Score | Level | What the operator does |
|---|---|---|
| 80-100 | **CRITICAL** | Act now. 100 = always-critical case (see below) |
| 60-80 | **HIGH** | Act today |
| 40-60 | **MEDIUM** | Check within the day, watch the next days |
| 20-40 | **LOW** | Review in the daily batch |
| < 20 | (none) | Not an anomaly. The detector decided; the score only says how close the day came |

**What raises a score.** Seven things, with weights learned per type from the labelled data:
1. how unusual the day is;
2. the size of the problem (share of payments lost, extra refusals, size of a surge);
3. the money involved;
4. how many days it has lasted;
5. whether it came back within a week;
6. the size of the merchant;
7. how many merchants are hit.

The anomaly page shows the two that pushed this score up most ("main factors").

**Always 100.**
- An accepted **contactless (NFC) payment above 2,500 DZD**: team rule.
- A **channel failing at 3 or more merchants on the same day**: the incident scores 100, and each merchant inside it
  keeps its own score.

**Food amounts.** A **Food & Dining payment above 25,000 DZD** is scored by how far above the limit it is:

| Payment | Score | Level |
|---|---|---|
| 25,000 DZD | 20 | LOW |
| 75,000 DZD | 40 | MEDIUM |
| 225,000 DZD | 60 | HIGH |
| 675,000 DZD | 80 | CRITICAL |

**Never below 20.** If the detector flagged a day, it is at least LOW, even when the score disagrees.

**Money: two different numbers.**
- *Payments at risk*: missing or refused payments × the merchant's usual ticket (drops, outages, refusals). This is
  money SATIM's network is losing.
- *Unusual value*: the gap between observed and usual value (surges, amount spikes). This is not a loss; it is a
  check for overcharging or entry errors.

**Order of the queue.** Highest score first. Ties are broken in this order:
1. more merchants affected (a shared incident before a single shop);
2. more money;
3. the most recent.

**Example from the official test (MEASURED).**

| Rank | Item | Score | Level |
|---|---|---|---|
| 1 | 5 Nov e-commerce failure: one incident, 29 merchants, 677,504 DZD of payments at risk | 100 | CRITICAL |
| 2 | MER-8657 amount spike: 3 days, 4.1 M DZD unusual value | 100 | CRITICAL (contactless cap on that day) |
| … | MER-7175: no payments for 5 days, 277,022 DZD at risk | 96.9 | CRITICAL |
| … | MER-3470: refusal spike, 162,315 DZD at risk | 67.5 | HIGH |
| last | MER-9398: payments at unusual hours | 20 | LOW |

**Other things on screen, and what they mean.**
- **Type ID** (e.g. N4 CHANNEL_SILENT): the type's line in the team's list (`docs/anomaly_types/README.md`).
- **Business rules page:** policy checks on single payments (duplicate charge, retried refusals, zero amounts,
  category limit). They are shown but are not detector anomalies.
- **Life cycle column (Merchants):** *churn risk* = a merchant fading out (WATCH ≤ 75 %, AT_RISK ≤ 50 % of its
  earlier level and still falling, STOPPED = no payment for 7+ days); *new merchant, unusual profile*. Information,
  never an alert.

## 3. B2 · Users and decisions map

| Who opens it | Decision they take | What they must see in the first 10 seconds | Where |
|---|---|---|---|
| **SATIM network operations** | Is a shared component (gateway, switch, channel) failing? Open an incident? | The top of the queue: any network incident (CRITICAL, N merchants, channel, DZD at risk) | Overview "Needs attention" (top of the queue) → "What first" incident → root cause |
| **SATIM analyst** | Which single-merchant alerts to confirm, escalate or dismiss today | Counts by level, then the queue in order, each row with score, level, money, type | Anomalies list (queue order) → anomaly page (explanation, main factors, day by day) |
| **Acquiring bank** (through SATIM) | Call the merchant? Check the terminal? Read decline codes? | The *Do first* line and the merchant's own history | "What first" *Do first* line; merchant page; bank report |
| **Merchant relationship / management** | Which merchants are fading out, and how much value is leaving | Merchants with churn risk and DZD lost per day | Merchants page, *Life cycle* column; merchant page note |

**Navigation path.** Overview (10 seconds: what is critical now, how much money) → "What first" queue (the order
to work in) → one anomaly (why, what to do) → merchant (history, life cycle).

**Traceability.**

| Choice | Where in the product |
|---|---|
| The landing view shows the top of the priority queue | `routers/overview.py`: `priority` = episodes ordered by `priority_rank`, top 8 |
| One ranked list across every type | `models/priority.py` `PriorityQueue` / `rank_items`; `Episode.priority_rank`, `Incident.rank` |
| Default order of the Anomalies list | `routers/anomalies.py` `sort=severity` → `priority_rank` |
| Who acts / *Do first* | `FIRST_ACTION` (`platform/backend/app/pipeline.py`), including the two rule anomalies |
| Churn on the Merchants page | `models/lifecycle.py` `merchant_watch` → `Merchant.lifecycle*` → *Life cycle* column |

## 4. B3 · Value case (official test period: 20 days, 36 merchants, 711 merchant-days)

| Item | Value | Tag |
|---|---|---|
| Card payments the network carries | ≈ 5.9 M DZD per day; median merchant-day 72,690 DZD (mean 169,394) | MEASURED (`X_test`, accepted payments) |
| Anomalies flagged | 61 merchant-days, 38 episodes ≈ **1.9 per day**, all confirmed by the statistical engine | MEASURED |
| Payments at risk on flagged days | **2.06 M DZD** (outages, drops, refusals), of which 677,504 DZD in the single 5 Nov incident | MEASURED |
| Unusual value to check | 5.58 M DZD (surges and amount spikes; not a loss) | MEASURED |
| Detection quality on real labelled days | 28 of 31 anomaly days caught, **0 false alarms**, 7 of 7 episodes | MEASURED (held-out labelled window) |
| Analyst time to review one alert | 15 min at ≈ 1,000 DZD/hour → **≈ 250 DZD per alert** | ASSUMED |
| Value of acting one day earlier on an interruption | about one merchant-day of payments: median 72,690 DZD | ASSUMED (the stop is fixed one day sooner) |
| Churn watch | MER-6434 at 55 % of its earlier level: **≈ 76,000 DZD of payments a day less** | MEASURED |

**Reading.** Reviewing every detected anomaly of the period costs about 39 reviews × 250 ≈ **10,000 DZD**. One
interruption caught a day earlier saves about 73,000 DZD. The 5 Nov incident alone carried 678,000 DZD in a day. The
detector side of the platform pays for its review time many times over, and its 0 false alarms on real labels keep
operator trust.

**The cost the team must fix (MEASURED).** The contactless rule fires on 358 of the 700 test merchant-days. As one
item per merchant-day it puts **338 CRITICAL items** in the queue: ≈ 17 a day and ≈ 85,000 DZD of review time. That
is eight times the cost of all real anomalies, and it pushes a 5-day interruption down to rank 343.
- **Proposal:** one item per merchant for the period (≈ 35 items, still CRITICAL).
- **Status:** decision pending with the team.
- **Data finding:** 78 % of accepted contactless payments are above 2,500 DZD, so the cap is probably not applied in
  this data. Confirm with SATIM before alerting merchants.

**Traceability.**

| Choice | Where in the product |
|---|---|
| Money at stake on every anomaly | `impact_dzd` (`statistical.impact_for`); payments at risk vs unusual value on the anomaly and incident pages |
| Money in the priority | `p_money` (a learned input of `models/priority.py`), and the queue's tie-break |
| False alarm = 4 missed days when choosing thresholds | `FALSE_ALARM_WEIGHT` (`ai_engine/models/metrics.py`) |
| Value lost per day for fading merchants | `value_lost_per_day` (`models/lifecycle.py`) |

## 5. B4 · Explanation standard

A non-technical operator must understand **what happened, compared with what, how unusual it is, and what was
checked**. Every explanation follows the same order:
1. **What, where, when.** "Channel outage (several merchants) at MER-1494 on Thursday 05 Nov"
2. **The fact, in the merchant's own numbers.** "2 of 8 E-commerce payments were declined"; "6 transactions instead of
   about 11 (−45 %)"
3. **How unusual, as odds.** "would happen by chance less than once in 10,000 normal days for this merchant"
4. **Against what.** "compared with its own previous 28 days, adjusted for the day of the week" (or "similar
   merchants in the same category" while history is short)
5. **What was checked.** For example "Checked: usual level still includes the incident of 05 Nov", holiday,
   new merchant, incomplete last day
6. **Why this priority.** Always-critical reason, or the two main factors ("how unusual the day is, duration")

**Forbidden terms.** Never in any explanation, list or screen:
- *fraud, fraude, suspicious, suspect, criminal, launder*: these are operational incidents;
- *poisson, z-score, surprise, log10, p-value*: statistics jargon the operator cannot act on.

The engine **refuses to produce** an explanation containing any of them (it raises an error).

**Words we use instead:** "unusual", "rise in refusals", "activity stopped", "payments at risk", "once in N normal
days".

**Traceability.**

| Choice | Where in the product |
|---|---|
| Order and wording of every explanation | `add_explanations`, `factor_text`, `odds` (`ai_engine/models/statistical.py`) → anomaly page *What happened* |
| Forbidden terms, enforced | `FORBIDDEN_TERMS` (raises an error) and engine check 4c (`tests/run_checks.py`) |
| "Checked: …" notes | `models/traps.py` `notes` → `trap_checks` on each anomaly |
| Why this priority | `priority_reason`, `priority_drivers` → anomaly page header and *main factors* |

## 6. Honest limits (for the Q&A)

- **Only t1 is learned.** The labels only say anomaly / normal, so the line between "anomaly" and "normal" is learned.
  Above it, the levels come from quantiles of labelled anomalies, fixed once (a business choice, documented in
  D-49). Real criticality labels from operators would let us learn them too.
- **Slow declines are weak** as day alerts (recall 0.22 on injected tests). That is why churn is a weekly watch list,
  not an alert.
- **The 3 real days still missed** are the soft first days of slow drops. Catching them would mean tuning on the 31
  labelled days, which we refuse to do.
- **Contactless:** the cap is most likely not applied in this data (see §4).
