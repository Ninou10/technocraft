# E3 · Next best action: who acts, what first, by when, and is it fixed yet

Business justification for the recommendation extension of the priority queue (spec §3.4 E3: "specifying who acts,
what to do first, and reflecting recovery dynamically without mutating raw data"). It builds on the priority score
(D-49, `ai_engine/models/priority.py`), the anomaly catalog (D-51) and the B1 impact matrix.

Status: **design, to be implemented on `merge-r3-main`** (`platform/backend/app/recommend.py`, §8). Numbers marked
*(to measure)* are filled from the pipeline output once it runs on the official data.

## 1. The problem it solves

The queue already says *what* is wrong and *how bad* it is (score 0-100, LOW / MEDIUM / HIGH / CRITICAL). What it
says next is one fixed sentence per anomaly type (`FIRST_ACTION` in round 3, `ISOLATED_ACTION` in main). This sentence
doesn't change with the situation:

- On 5 Nov, 29 merchants fail on e-commerce. A per-type sentence says "call the merchant" 29 times. The right action
  is **one** SATIM operations ticket on the gateway.
- A terminal that failed for the third time in a week needs a technician visit, not a third phone call.
- An alert raised only by the learned layers, on a holiday or for a 5-day-old merchant, should be **checked before
  anyone is called**: B1 counts one false alarm as costly as four missed days.
- Nothing tells the operator **by when** to act, or whether the problem has **already recovered**.

## 2. What every queue item gets

| Field | Example (5 Nov e-commerce incident) |
|---|---|
| Action (closed playbook, ID `A01`…) | A01 · Open one ticket on the E-commerce gateway; do not call the 29 merchants one by one |
| Owner | SATIM operations (network) · acquiring bank (merchant terminal) · merchant relations (churn, onboarding) · analyst (watch) |
| Deadline | acknowledge within 15 min, first action within 1 h (CRITICAL) |
| Escalation | not acknowledged by the deadline → shift lead; not recovered by 2× the deadline → operations manager |
| Why (2-3 facts) | "29 merchants, same channel, same day" · "43% of e-commerce payments declined vs 3% usually" · "≈ 28,000 DZD of payments at risk per hour" *(to measure)* |
| Message (EN / FR template, filled with numbers) | text to paste into the ticket or the e-mail to the bank |
| Resolved when | e-commerce decline rate back under 2× usual at ≥ 80% of the 29 merchants for one full day |
| Status (computed) | OPEN → RECOVERING → RESOLVED, or STILL FAILING |

The text is fixed templates filled with computed numbers. No generated text and no external AI service
(data residency), no card data, and the forbidden-wording check is applied as on reports.

## 3. Stage A: decision table (deterministic, explainable, built now)

The rules are checked in order. The first **scope** rule that matches chooses the action family. **Modifiers** then
adjust the action and its urgency. Every rule that fires is listed in "Why".

**Scope**
| # | When | Action | Owner |
|---|---|---|---|
| S1 | network incident: one channel failing at ≥ 3 merchants (`CHANNEL_OUTAGE`) | one ticket on the channel; member merchants linked, no separate action | SATIM operations |
| S2 | rule anomaly (contactless above 2,500 DZD, food above 25,000 DZD) | check the terminal's limit configuration, with the queue's grouping (per merchant-day today; per merchant per period is proposed, not decided) | acquiring bank |
| S3 | churn watch (catalog N11) | commercial follow-up call | merchant relations |
| S4 | new merchant in warm-up (catalog N3) | onboarding check of the terminal set-up; no alarm call | acquiring bank |
| S5 | any other anomaly | the type's playbook action: the `FIRST_ACTION` sentence word for word, given an ID, so the "Do first" line and the action card always say the same thing | per type, B1 §1 |

**Modifiers**
| # | When | Effect |
|---|---|---|
| M1 | still failing on the last complete day and level ≥ HIGH | contact by phone, not e-mail; deadline halved |
| M2 | ≥ 2 earlier episodes of this merchant in 7 days (`p_recurrence`) | step up the action: technician visit / terminal replacement instead of a call |
| M3 | `INTERRUPTION` lasting ≥ 3 days | also ask whether the merchant has stopped trading (feeds the churn watch) |
| M4 | low trust: learned layers alone, public holiday, or < 14 days of history | prefix "Verify first: open the day's transactions before contacting anyone" |
| M5 | money at risk ≥ `URGENT_DZD_PER_HOUR` | deadline at most 1 h, whatever the level |

**Deadlines by level** (proposal; SATIM's real service levels replace these, see §7)
| Level | Acknowledge | First action | Notification |
|---|---|---|---|
| CRITICAL (80-100) | 15 min | 1 h | immediate |
| HIGH (60-80) | 1 h | 4 h | immediate |
| MEDIUM (40-60) | same day | next business day | daily list |
| LOW (20-40) | - | weekly review | weekly digest only (alert fatigue) |

**Money at risk per hour** = the merchant's usual accepted value per day × share of payments lost (`p_size`) / 24.
The data shows no daily rhythm (D-37: 2.8-5.5% of payments per hour in every category), so a flat day is assumed.
With real hourly data, the hourly weights of D-37 would be used instead.

## 4. Recovery, tracked from the data (the "dynamic" part of E3)

Each action has a **resolved when** test, evaluated on every pipeline run and every live refresh (the live feed
exists on main). The test only reads the merchant-day results: transactions, `is_anomaly` and the submitted scores
are never changed.

| Family | Recovered when (one complete day) |
|---|---|
| interruption, drop, partial outage | payments ≥ 80% of the usual count |
| declines (all or one channel) | decline rate ≤ usual + ½ of the excess at the alert |
| channel outage (network) | condition above met by ≥ 80% of the member merchants |
| surge, amount spike, cancellations, refunds | back inside the merchant's usual band (not flagged, score < 20) |

Status: **OPEN** (no normal day yet) → **RECOVERING** (1 normal day) → **RESOLVED** (2 normal days in a row).
An item past its deadline and still failing is **STILL FAILING** and is shown one level higher in the queue. The
displayed level changes, the stored score does not. Resolved items leave the top of the queue but stay in the
history. Statuses live in their own table (`recommendation_status`, keyed by queue item id), rebuilt on each run.

Side effect that matters for later stages: **time-to-recover is measured automatically**, so outcomes are collected
without asking operators to label anything.

## 5. Stage B: "cases like this one" (computable now)

For each item: how many past items have the same catalog type (and channel), and how many days they lasted. On the
hackathon data, the durations come from the labelled episodes of `y_train_labels.csv` (1 Sep - 24 Oct). Example
wording: "Similar drops lasted 2 days (median of 9 labelled cases)" *(to measure)*. This tells the operator whether
waiting is reasonable.

## 6. Stage C: learn which action works (roadmap)

Once operators click "done: action Axx" and §4 measures the time to recover, each (type, context) cell can rank its
actions by median recovery time, with a small share of exploration. **Not trainable on the hackathon data:** no record
of actions taken exists. This is stated in the pitch as the next step, not presented as done.

## 7. Value of the recommendations (totals in B3, `docs/business/BUSINESS.md`)

- **Calls saved:** a network incident becomes 1 ticket instead of N calls (5 Nov: 29 → 1). At an assumed 10 min per
  call, that is about 4.7 analyst-hours on one day.
- **Faster action where the money is:** deadlines follow money per hour. At the B1 figure (≈ 678,000 DZD at risk on
  5 Nov), each hour of delay is ≈ 28,000 DZD of payments not made.
- **Fewer false-alarm calls:** M4 "verify first" stops calls on low-trust alerts (B1: false alarm = 4 missed days).
- **Less noise:** LOW items go to a weekly digest instead of interrupting someone.

*What would change our mind:* SATIM's real service levels and cost per analyst hour (they set the deadline table and
the 10-min assumption); operators overriding the same rule repeatedly (that rule is wrong); hourly rhythm in real data.

## 8. Traceability (filled in when implemented)

| Choice here | Parameter (planned) | Screen (planned) |
|---|---|---|
| Playbook actions and owners | `PLAYBOOK` (`platform/backend/app/recommend.py`) | "Recommended action" card on queue items, anomaly and incident pages |
| Scope rules S1-S5, modifiers M1-M5 | `SCOPE_RULES`, `MODIFIERS` | "Why" lines under the action |
| Deadlines by level | `SLA_BY_LEVEL` | deadline chip, overdue badge |
| Money per hour threshold | `URGENT_DZD_PER_HOUR` | "DZD at risk per hour" on the card |
| Recovery tests | `RECOVERY_RULES` | status chip OPEN / RECOVERING / RESOLVED / STILL FAILING; queue filter |
| Similar cases | `similar_cases()` | "Cases like this one" line |

## Appendix · Other ideas considered (ranked by value / effort for the remaining time)

| Idea | Spec | Value | Effort | Verdict |
|---|---|---|---|---|
| Next best action + recovery (this document) | E3 | high | medium | **build now** |
| Feedback buttons (confirmed / false alarm / fixed by Axx) | B1 §6, E3 | high: first real severity labels | low | build with this |
| 7-day forecast per merchant with intervals and backtest | E1 | medium-high | medium-high | if time allows |
| Intraday "expected by now" silence alert on the live feed | E3 / E1 | high on real data, low on flat synthetic hours | medium | roadmap |
| What-if slider on the false-alarm weight (alerts/day vs DZD missed) | B1, B3 | high for the pitch | low-medium | candidate |
| Grounded Q&A over computed metrics, local only, refuses "fraud" | E2 | high for the jury | high | roadmap |
| Per-bank scorecards (time to recover) | E4 | high | blocked: the acquiring bank is not in the data (O-7) | per channel / category instead |
