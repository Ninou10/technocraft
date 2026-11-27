# Bank reporting: design (FR-13, FR-14)

## Goal
Turn the model's anomalies into **incidents** (anomalies grouped by a shared, statistically significant pattern)
and produce **grounded reports** for acquiring banks / SATIM management.

## Pipeline
```
anomalous merchant-days ──► 1 describe (date, family, failing channel, category)
                         ──► 2 candidate patterns per day   (same failing channel | same category+family | same family)
                         ──► 3 significance vs ALL merchants that day (binomial tail vs period anomaly rate, lift)
                         ──► 4 greedy assignment (strongest pattern first) + merge consecutive days of the same pattern
                         ──► 5 leftovers = isolated incidents (one merchant's consecutive anomalous days)
                         ──► 6 analysis: merchants, near-misses, timeline, payments at risk, owner + first step
                         ──► 7 report = fixed template filled with computed numbers ──► snapshot (immutable) ──► print / PDF / Excel
```

## Rules (fixed before testing)
* A merchant uses a channel when it is >= 5% of its usual payments.
* Failing channel of a merchant-day: channel decline evidence >= 2 (1-in-100) → "declines"; else channel volume
  evidence >= 2 on an active day → "volume"; a day without payments fails on all channels.
* A pattern is kept when >= 3 merchants share it, lift >= 2 and the chance of such a concentration is below 1 in 1,000
  (binomial tail, base rate = share of anomalous merchant-days in the period).
* Near-misses: users of the failing channel, not flagged, with channel evidence >= 1 (1-in-10) on the same days.
* Every anomalous merchant-day belongs to exactly one incident.
* Reports never contain free AI text: sentences are templates filled with computed values; forbidden wording is
  checked on every generated report; card data is never used.

## Report types
* **Period report**: header, executive summary, key figures, incidents ranked by payments at risk, isolated anomalies,
  method & limits.
* **Incident report**: what happened, shared pattern + evidence, merchants (+ near-misses), timeline, impact, owner,
  first step.
Reports are stored as snapshots (they never change after generation, even if the data is re-scored).

## Validation
* Official test data: the 5 Nov e-commerce incident must be one incident (not 16 alerts).
* test2.xlsx (known truth): the designed 10 Nov e-commerce outage must be grouped into one incident with the
  designed merchants; isolated designed anomalies must stay isolated.

## Languages
Reports are generated in the **platform language** (EN / FR switch, FR-15). Both versions use the same computed facts;
only the template differs. All report wording lives in `backend/app/i18n.py` (labels, sentence templates, number and date
formats, Excel headers). Merchant explanations are the AI engine's own explanations, translated template by template.
Forbidden wording is checked in both languages. A saved report keeps the language it was generated in.