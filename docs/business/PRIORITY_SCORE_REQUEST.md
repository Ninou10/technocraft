# Request: priority score (0-100) computed after detection

> Written from the team's instructions to Claude (2026-11-27), cleaned up into one prompt.
> Branch: `round3-engine`. Status of the implementation: see `ai_engine/DECISION_LOG.md` (priority-score entry).

## 0. Context and the hard constraint

- Find the scoring function and check whether it runs **after** the anomaly detection.
- **The anomaly detection must not care about the result of the scoring function.** The scoring must not
  contribute to the detection in any way: `is_anomaly` (and the detection's `anomaly_score`, used in the submission)
  are decided first, and the score is computed on top of them.
- Check whether the current criticality scoring uses the y-labels.
- The current criticality scoring must be replaced by a different scoring function, described below.

## 1. Learn the weights from the labels

- The score uses the parameters the repo's criticality is already built from (read the repo for them; there are 3 or 4).
- The score starts at 0 and ends at 100.
- The weights of these parameters are **learned from the y-labels**.

## 2. Four thresholds per anomaly type

For each anomaly type there are four thresholds `t1 < t2 < t3 < t4` on the type's score:

| Range | Meaning |
|---|---|
| `[0, t1]` | not an anomaly |
| `[t1, t2]` | LOW criticality anomaly |
| `[t2, t3]` | MEDIUM |
| `[t3, t4]` | HIGH |
| `[t4, 100]` | CRITICAL |

- `t1` comes from the labels (the model learns its weights and the anomaly / not-anomaly line).
- `t2`, `t3`, `t4` are then assigned per type, based on the type of the anomaly.
  Chosen: **quantiles of that type's labelled anomalies, shifted by how serious the type is** (a serious type reaches
  HIGH / CRITICAL sooner).
- This is only done for the types whose score is computable.

## 3. Always-critical cases score 100

The cases that cannot be computed this way and are clearly stated as always critical score **100** directly:

- **Contactless rule (team note "2500da"):** a payment made with Contactless / NFC whose amount is above
  **2,500 DZD** is a critical anomaly and scores 100.
- **Channel outage:** one channel failing at >= 3 merchants on the same day (the only other always-critical type).

- **Food rule (team note "ta3 lfood"):** an accepted Food & Dining payment above **25,000 DZD** is an anomaly; the
  distance from the amount to 25,000 DZD sets its criticality. Chosen: 25,000 = 20 (LOW), 75,000 = 40 (MEDIUM),
  225,000 = 60 (HIGH), 675,000 = 80 (CRITICAL) (x1 / x3 / x9 / x27 the limit; first x2 steps, widened on request so that
  80 is a really large amount).
- Both rule anomalies are added to the anomaly types (`docs/anomaly_types/README.md`, R1 / R2) and each hit is its own
  merchant-day item in the priority queue; they are not part of the submission.

## 4. Map every type onto the same 0-100 scale

For each computable type, apply a function `f` to the type's score `x`:

- strictly increasing: `x > y  =>  f(x) > f(y)`;
- `f(t1) = 20`, `f(t2) = 40`, `f(t3) = 60`, `f(t4) = 80`;
- any value between `t_k` and `t_k+1` is mapped between the corresponding values (e.g. between `t1` and `t2` -> between
  20 and 40);
- find a very good function for this (smooth, well behaved).

The mapped value is the score that is **shown** (instead of the type's raw `t1..t4` scale), and it is used both:
- to say whether the anomaly is LOW, MEDIUM, HIGH or CRITICAL, and
- to order anomalies in the priority queue.

**Floor:** the scoring is not perfect, so for a day that the detection flagged as an anomaly, the score is
`max(20, f(x))`: a detected anomaly is never below 20 (never "not an anomaly").

## 5. Priority queue

- Put a priority queue in the system so that all anomalies of all types can be ordered on the same scale.
- Display the list of anomalies ranked by it.

## Answers given during the work

| Question | Answer |
|---|---|
| What is the "2500da" anomaly? | Contactless / NFC payment above 2,500 DZD -> critical, score 100 |
| Which parameters? | The ones in the repo (the current criticality / severity inputs) |
| Always-critical types besides the contactless rule? | Channel outage only |
| How to set t2-t4? | Quantiles of the type's labelled anomalies + type seriousness |
| Which branch? | `round3-engine` |
| Contactless hits: how shown? | Every merchant-day is its own CRITICAL item in the queue; not in the submission |
| Food: how does the distance set the score? | Claude's choice, then widened: x1 / x3 / x9 / x27 the limit -> 20 / 40 / 60 / 80 |
| Overfitting | Never tune the engine or the score to the test files or the labelled days |
