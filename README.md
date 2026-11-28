# SATIM Payment Anomaly Intelligence: handoff and merge guide

> **Who this is for.** A teammate (and their AI assistant) who has a **different / re-optimised version of the AI
> engine (the "baseline")** and wants to merge it with this repository. The guide states what exists here, the
> **exact contract** between the platform and the engine, what each piece depends on, and how to merge without
> breaking the platform.
>
> **How to read it.** Every statement is either **FACT** (verifiable in the code: a `file:line` is given),
> **DECISION** (a choice we made, with its reason and when it should change), or **OPEN** (not decided / known issue).
> When a reason no longer holds in your version, the decision it supports should be revisited, not kept blindly.

TechnoCraft 2026 hackathon (ENSIA × SATIM, 26–28 Nov 2026). The platform monitors merchants' card-payment activity,
detects **operational** anomalies (outages, rejections, drops, surges: **never "fraud"**), explains them, and turns
them into decisions (incidents, bank reports).

---

## 1. Repository state

| Item | Value |
|---|---|
| Layout | `ai_engine/` (detection model, standalone) · `platform/` (FastAPI backend + React frontend, runs the engine) · `.gitignore` |
| Last pushed commit | `341595b` "MVP version" on `origin/main` and `origin/pipeline-models` (local branch `feature-selection`) |
| **Not yet committed** | everything listed in §10 (incidents, bank reports, EN/FR language, "show loaded data only", test files). Run `git status` |
| Never committed (gitignored) | raw data files (`X_*.csv`, `y_pred_template.csv`: masked card numbers), `platform/backend/.env` (secrets), `platform/backend/var/` (database, uploads), the PDF, `node_modules`, `dist` |

Detailed docs: `ai_engine/README.md`, `ai_engine/DECISION_LOG.md` (D-01 … D-23), `ai_engine/audit/`,
`platform/README.md`, `platform/docs/REQUIREMENTS.md` (FR-01…FR-15, NFR-01…09), `platform/docs/VERIFICATION.md`,
`platform/docs/BANK_REPORTING.md`, `platform/test_data/README.md`.

---

## 2. Architecture in one picture

```
 Browser (React 18 + Vite + TypeScript, EN/FR)
        │  /api/*   JWT access token (memory) + refresh token (httpOnly cookie)   Accept-Language: en|fr
        ▼
 FastAPI (platform/backend/app)
   ├─ routers/       auth · meta · overview · merchants · anomalies · transactions · predictions · admin · datasets · reporting
   ├─ pipeline.py    THE ONLY PLACE THAT CALLS THE AI ENGINE  (clean → build_daily → model.predict → tables)
   ├─ incidents.py   groups anomalous merchant-days into incidents (statistical significance)
   ├─ reports.py     period / incident reports (fixed templates filled with numbers), snapshots, Excel
   ├─ i18n.py        EN/FR wording, translation of the engine's explanations, translated API errors
   └─ SQLite (WAL)   transactions · merchant_days · episodes · merchants · users · refresh tokens · audit · datasets · runs · reports
        ▲
        │ imports (sys.path = ai_engine/)
 ai_engine/
   ├─ data/cleaning.py          clean(raw) -> (clean_df, report)
   ├─ data/daily_features.py    build_daily(tx, grid_file, labels, dispersion) -> merchant-day features + references
   ├─ models/statistical.py     TYPE_LABEL, CHANNEL_NAMES, explanation templates, episodes, criticality
   ├─ models/ensemble.py        RankEnsemble (statistical + logistic regression + autoencoder, rank fusion)
   └─ models/saved/ensemble.joblib   the fitted model the platform loads (scikit-learn 1.9.1 pickle)
```

---

## 3. The AI engine as shipped here (summary; full detail in `ai_engine/README.md`)

| | |
|---|---|
| Unit of analysis | **merchant-day** |
| Reference ("normal") | median of the merchant's previous **28 days**, weekday-adjusted; merchants with < 14 days of history use **same-category merchants on the same date** (`ai_engine/data/daily_features.py:156-175`, `WINDOW=28`, `MIN_OWN_HISTORY=14`) |
| Detectors | statistical engine (Poisson / negative-binomial tail probabilities, −log10 P signals), logistic regression and autoencoder on 24 merchant-normalised features |
| Fusion | percentile rank of each detector vs the training distribution, weights `{statistical: 0, logistic: 1, autoencoder: 1}`, **threshold 0.9495** (score = mean rank, not a probability) |
| Guards | holiday guard, burn-in 7 days + warm-up 7 days for new merchants (`models/statistical.py:16-17`), episodes with hysteresis |
| Official test result | **711** merchant-days, **54** anomalous, **32** episodes (after clipping, §6), Nov 5 e-commerce incident: 15–16 merchants |
| Pin | `scikit-learn==1.9.1` exactly (the pickle needs it); pandas 2.3.1, numpy 2.3.2, scipy 1.18.1, joblib 1.6.0 |

---

## 4. ⚠️ The engine ↔ platform contract (read this before merging)

The platform touches the engine in **one function**: `compute()` in `platform/backend/app/pipeline.py:78-150`.
If your engine keeps this contract, the platform works unchanged. If it does not, adapt **only `compute()`**
(it is the adapter), not the routers.

### 4.1 Imports (`pipeline.py:20-30`)
```python
from data.cleaning import clean                 # clean(raw_df) -> (clean_df, report_dict)
from data.daily_features import build_daily     # build_daily(tx, grid_file=None, labels=None, dispersion=1.0) -> DataFrame
from models.statistical import TYPE_LABEL       # {anomaly_type_code: English label}
joblib.load("ai_engine/models/saved/ensemble.joblib")   # object with .predict(daily) and attribute .dispersion
```

### 4.2 Columns of `clean()` output that the platform reads (`pipeline.py:83-106`)
`merchant_id, transaction_date, date (YYYY-MM-DD string), hour, amount, amount_valid, payment_channel,
transaction_status, merchant_category`. **`masked_pan` must be gone** after cleaning (the platform never stores it).

### 4.3 Columns of `model.predict(daily)` that the platform reads (exhaustive, from `pipeline.py`)
| Group | Columns |
|---|---|
| Keys | `merchant_id, date, merchant_category, is_holiday` |
| Day values | `tx_count, n_declined, n_cancelled, n_refunded, amount_accepted_sum, declined_rate, cancelled_rate, refunded_rate, amount_median, max_gap_hours` |
| References ("usual") | `expected_count, ref_declined_rate, ref_cancelled_rate, ref_refunded_rate, ref_amount_median, ref_max_gap_hours, reference_source` (`own_history` / `blend_peers` / `category_peers` / `no_history`) |
| Decision | `anomaly_score (0..1), is_anomaly (0/1), anomaly_type, criticality (CRITICAL/HIGH/MEDIUM/LOW/""), impact_dzd` |
| Episodes | `episode_id` (format **`MER-<digits>-E<digits>`**, validated by `routers/common.py: EPISODE_ID`), `episode_type` |
| Explanation | `explanation, contributing_factors` (factors joined by `" | "`) |
| Model evidence | `rank_statistical, rank_logistic, rank_autoencoder, autoencoder_top_features` |
| Channels (incidents) | `surprise_channel_declined_max, surprise_channel_low_max, worst_channel_declined, worst_channel_low, ref_ch_{ecom,pos,app,nfc}_share, network_channel, network_merchants` |

### 4.4 Codes and texts the platform depends on
| Dependency | Where used | What breaks if you change it | Detected by |
|---|---|---|---|
| `anomaly_type` codes: `INTERRUPTION, DROP_VOLUME, PARTIAL_OUTAGE, CHANNEL_DROP, CHANNEL_OUTAGE, SPIKE_DECLINED, CHANNEL_DECLINED, ATYPICAL_SURGE, SPIKE_AMOUNT, AMOUNT_DROP, CANCELLATION_SPIKE, REFUND_SPIKE` | `incidents.py: FAMILY`, `i18n.py: TYPES`, `routers/anomalies.py: PRIMARY` | new codes get no French label, no incident family, no "primary indicator" | add the code to these 3 maps |
| English **explanation templates** (`models/statistical.py:331-407`: `factor_text`, `add_explanations`, `odds`) | `i18n.py: explanation(), factor()` translate them to French **template by template** (regex) | French screens show English fragments | `tests/test_language.py::test_every_engine_explanation_translates_fully` |
| Engine channel spelling `CHANNEL_NAMES` (`statistical.py:41`, note **"TPE / POS terminal"** lowercase t) | `i18n.py: _CH_EN_FR` | channel names untranslated in French | same test |
| Channel keys `ecom, pos, app, nfc` | `pipeline.py: CHANNEL_KEYS`, `incidents.py: CHANNELS` | channel incidents not found | `test_reporting.py` |
| Score meaning (mean percentile rank, threshold 0.9495) | UI shows the score as given; nothing hard-codes 0.9495 in the platform | nothing breaks; update the wording in the docs | — |

### 4.5 Forbidden wording
The engine raises if an explanation contains a forbidden term (`statistical.py:403-406`); the platform checks again
(reports: `reports.py: FORBIDDEN`, tests: `BANNED`). Keep both.

---

## 5. Data flow: upload → platform (exact, step by step)

1. **Upload**: `POST /api/admin/datasets` (admin), `routers/datasets.py`. Received in 1 MB chunks, max 50 MB;
   `.csv` or `.xlsx` only; Excel = first sheet, converted to CSV; `validate()` refuses the file (with the reason) if a
   column of the 7 is missing, no rows, > 5 % unreadable dates, unknown status, or < 95 % `MER-1234`-like ids.
   Stored in `var/uploads/`, becomes the **active dataset**, audit-logged, scoring started in the background.
2. **Run**: `pipeline.py: run_pipeline()`: one run at a time (lock), `PipelineRun` row, source = active upload, else the
   official `X_test` + 711-row template (`active_source()`).
3. **Engine** (`compute()`):
   - clean `X_train` (history, 1 Sep–24 Oct) and the uploaded file with the same `clean()`;
   - **monitoring start = earliest date of the uploaded file** (`pipeline.py:92`; nothing is hard-coded);
   - monitored merchants = merchants present in the file (`:93`);
   - input = history **of the monitored merchants, before the monitoring start** + the uploaded rows (`:94`);
   - `build_daily` → `model.predict` → per merchant-day results; episodes built; **an episode that starts in the history
     is cut to its monitored part** (`:131-133`).
4. **Store**: one DB transaction: delete previous data, insert transactions / merchant-days / episodes / merchants,
   counters count **monitored rows only**, run marked success (failure keeps the previous data).
5. **Show**: every API period is clamped to **[monitoring start, last date]** (`routers/common.py: data_bounds,
   resolve_period`); the UI reloads.

**DECISION (agreed with the product owner): the platform shows only the loaded data.** History is used by the
engine as the merchants' reference and appears only as the "usual" value next to an observed value (required by
the spec: "observed value vs historical reference"). No history day, row, anomaly, chart point or comparison
period is displayed. Tested by `tests/test_api.py::test_history_is_never_shown`.

---

## 6. Platform features (current)

| Page (route) | What it shows | Backend |
|---|---|---|
| Overview (`/`) | KPIs, daily activity, "needs attention", channel / category breakdowns; "vs previous period" only when that period is inside the loaded data | `/api/overview` |
| Anomalies (`/anomalies`, `/anomalies/:id`) | episodes; detail = plain-language explanation, observed vs usual, contributing factors, model evidence, context chart | `/api/anomalies` |
| **Reports** (`/reports`) | **incidents of the period** (anomalies grouped by shared cause, ranked), **download report as Excel or PDF**, saved report snapshots; incident detail `/reports/incidents/:id` | `/api/incidents`, `/api/reports`, `/api/reports/{id}/excel` |
| Merchants (`/merchants`, `/merchants/:id`) | status per merchant; daily activity vs usual, rejection rate, channels, anomalies | `/api/merchants` |
| Transactions (`/transactions`) | records (no card data) | `/api/transactions` |
| Look ahead (`/forecast`) | 7-day forecast (E1): network, categories, merchants, 80% ranges, days to prepare for, backtest vs simple methods | `/api/forecast` |
| Payment channels (`/channels`) | radar of the last 14 days per channel, network or one category; red 0.9 ring = engine alert level; what to focus on | `/api/channels/radar` |
| Load data (`/data`, admin) | upload CSV/XLSX → validated → scored → dashboard; switch datasets (operator statuses archived, not deleted) | `/api/admin/datasets` |
| Administration (`/admin`) | run pipeline, download `y_pred_anomalies.csv` (711 rows), accounts, audit | `/api/admin/*` |
| Language | EN / FR switch at the top right (and on the sign-in page); whole platform + reports + API errors | `Accept-Language` header |

### 6.1 Incidents and bank reports (spec extensions E3 + E4) — `incidents.py`, `reports.py`, `docs/BANK_REPORTING.md`
- **Grouping rule (fixed before testing):** for each day, candidate patterns = same failing channel (declines / volume),
  same category + anomaly family, same family network-wide. A pattern is kept if **≥ 3 merchants**, **lift ≥ 2** vs the
  period's anomaly rate, and **binomial chance < 1/1000** against **all** merchants that day. Strongest pattern first;
  consecutive days merged; leftovers = merchant-specific incidents. Every anomalous merchant-day is in exactly one incident.
- **Near-misses:** users of the failing channel not flagged but with weak evidence the same day (true scope of an outage).
- **Validated:** official data → Nov 5 = one e-commerce incident (15 merchants, chance ≈ 1 in 52 million; channel rejected
  42.6 % vs 3.5 % usually; 11 near-misses). `test2.xlsx` → the designed 10 Nov outage grouped with exactly its 15 merchants.
- **Reports** are not AI-written: fixed EN/FR templates filled with computed numbers, forbidden wording checked,
  stored as immutable snapshots, exported to Excel; PDF via the browser's print dialog.
- **Depends on the engine only through** §4.3 channel columns + `anomaly_type`, `impact_dzd`, `criticality`, `episode_id`.

### 6.2 Language (EN/FR) — `frontend/src/i18n.tsx`, `frontend/src/fr.ts`, `backend/app/i18n.py`
- UI strings go through `t("English text")`; `npm run build` **fails** if a string has no French entry
  (`frontend/scripts/check-i18n.mjs`).
- Backend returns type labels, explanations, factors, indicators, incidents, reports and errors in the request language.

### 6.3 Real-time analysis (FR-16) — `live.py`, `routers/live.py`, `pipeline.apply_changes`, `frontend/src/live.ts`, `pages/Settings.tsx`, `docs/REALTIME.md`
- **Parameters** page: bank DB connection (SQLite / PostgreSQL / MySQL, read-only, password encrypted) + auto-refresh period.
- Each refresh: read rows after the saved cursor → engine `clean()` → re-score loaded file + live rows → **append** new
  transactions, **update only changed** merchant-days / episodes / merchants → change log (topics, dates, merchants, categories).
  Cursor + rows + log in one transaction (exactly once). Last live day is shown but not scored until complete.
- Browser polls `/api/live/status`; each `useApi(path, scope)` re-fetches only when a change concerns its scope.
- **Contract impact:** `compute()` takes `live=` / `closed_through=` and renumbers episodes **per merchant**
  (`stable_episode_ids`) because the engine's global counter renames later merchants' episodes when one is added.
  If your engine numbers per merchant, that step is a no-op. Bottleneck: `daily_features.amount_shift` (~55% of a refresh).
- Demo feed: `platform/tools/live_feed.py` + `platform/test_data/live_demo.xlsx` (generate_live_demo.py).

### 6.4 Security / privacy (NFR)
bcrypt; JWT access 15 min in memory; refresh 7 days httpOnly SameSite=Strict cookie on `/api/auth`, rotated, reuse
revokes the family; login rate limit 5/15 min; `X-Requested-With` on cookie endpoints; CORS, CSP; roles server-side;
audit log; **card data never stored or returned**; **no external AI API** (data residency).


### 6.5 Look ahead, 7-day forecast (spec E1) — `app/forecast.py`, `routers/forecast.py`, `pages/LookAhead.tsx` (D-52)
- Forecast = merchant's usual level (last 28 normal days, de-seasonalised; anomaly and holiday days left out) × its
  category's weekday factor (shrunk towards the network factor) × holiday factor (measured on past holidays, else 0.75).
  About one number per merchant: nothing to overfit on 74 days.
- 80% ranges from backtest errors; coverage measured on dates not used to set them. Rolling-origin backtest vs "same
  weekday last week" and "average of the last 7 days". Official data, payments: network error 4.9% (baselines 7.4% /
  8.0%), per merchant 23.3% (34.7% / 27.3%); range coverage 76% per merchant, 88% network.

### 6.6 Payment channels radar — `app/channels.py`, `routers/channels.py`, `pages/Channels.tsx` (D-53)
- Per day and channel (network or one category; categories under 3 merchants merged into "Other"): payments, accepted,
  value, acceptance, share of the day's ACCEPTED payments vs its usual share.
- Radius = 1 − 10^(−rarity / 3.5): the engine's alert level lands exactly on 0.9, 1.0 is never reached; a network
  incident on a channel (5 Nov e-commerce) is drawn on the ring with its id; a day when every channel moves together
  (1 Nov holiday) stays inside.

### 6.7 Data switch archives operator actions (D-54)
- When another data file becomes active, saved reports and acknowledgement clocks are removed, operator statuses are
  archived (`RecommendationAction.archived`): no old "Done" reappears, the audit of who did what and the learned action
  choice (`smart_recs.action_stats`) are kept.

---

## 7. Tests and how to verify

```bash
cd platform/backend && python -m pytest -q      # 60 tests (security, privacy, wording, API, datasets, incidents, reports, language, history hidden, real-time)
cd platform/frontend && npm run build           # translation completeness + type-check + build
cd ai_engine && python tests/run_checks.py      # engine checks (leakage, reproducibility, ...)
```

**Tests that assert numbers of the current model** (update them if your baseline changes the predictions; the
change itself is expected, not a bug):

| Test | Asserted value |
|---|---|
| `test_api.py::test_predictions_match_the_711_rows_of_the_submission` | 711 merchant-days, **54** anomalous |
| `test_api.py::test_submission_equals_engine_output` | platform CSV == `ai_engine/y_pred_anomalies.csv` (regenerate that file with your engine) |
| `test_api.py::test_history_is_never_shown` | MER-8410's episode crossing the boundary (24→29 Oct) is shown as 25 Oct, 5 days |
| `test_reporting.py::test_nov5_ecommerce_is_one_incident` | top incident = e-commerce declines on 2026-11-05, ≥ 10 merchants |
| `test_reporting.py::test_every_anomaly_in_exactly_one_incident` | sum of incident merchant-days == 54 |
| `test_language.py::test_french_platform_responses` | top incident title starts with "Refus sur" |

Data facts asserted (independent of the model): 8,693 cleaned test transactions (8,790 raw), 36 merchants,
7 categories, monitoring 2026-10-25 → 2026-11-13.

**Extra test files with known answers** (`platform/test_data/`, generated by `generate_test_data.py`, seed 2026):
`test2.xlsx` (35 existing + 3 new merchants, 30 expected anomalies), `test3.xlsx` (3 new merchants only, 3 expected),
`test4.xlsx` (10 unseen merchants, 14 Nov–13 Dec, unseen anomaly types, 31 expected). Expected outputs in `*_expected.xlsx`.
Upload them on the Load data page to compare your engine with this one.

---

## 8. Known issues and open decisions (useful for your optimisation)

| # | Status | Issue | Evidence | Options |
|---|---|---|---|---|
| O-1 | OPEN | **New merchants on dates where no established merchant is active get no reference** for ~3 weeks (peer reference needs merchants with ≥ 14 days of history *on the same date*) | `test4.xlsx`: 15 anomalous days found vs 31 expected, all after 4 Dec | peers from the most recent history (not same-date), category-level priors, shorter warm-up |
| O-2 | OPEN | **Refund wave missed** (MER-9505, test4, 8 Dec: 7 of 16 refunded) | statistical engine flags it (sig_refunded 9.15) but its fusion weight is 0; LR coefficient on refunds is negative (no refund waves in the training injection) → score 0.573 | "safety net": extreme statistical evidence alone raises an alert (proposed D-24, must be validated on CV first); add refund waves to the injection |
| O-3 | OPEN | D-23: statistical engine alone vs ensemble | `ai_engine/DECISION_LOG.md` | decide on CV only (pre-registration discipline: test is report-only) |
| O-4 | OPEN | History rows are **stored** in the DB (tagged `history`) and only **hidden** by the API | `pipeline.py:94`, `run_pipeline` inserts all rows | keep history in memory only, store only the loaded rows (requires computing channel "usual" rates during `compute`) |
| O-5 | OPEN | French wording written by us, not yet reviewed by a native speaker | `frontend/src/fr.ts`, `backend/app/i18n.py` | review before the demo |
| O-6 | DECISION | PDF via the browser print dialog, no server PDF library | `Reports.tsx` | add a PDF library if a real file download is required |
| O-7 | DECISION | Card BIN not used for grouping (privacy-safe default); acquiring bank absent from the data | `incidents.py` | ask the Client Desk |

**Planned, not built:** intraday scoring of the day in progress ("expected by now" + silence detection; the built
real-time feed scores complete days only, §6.3), decision helper (call / escalate / watch / normal), 7-day forecast (E1),
feedback-gated model improvement. The real-time design keeps the same rule: live data shown alone, history read-only.

---

## 9. Merge guide (for the AI doing the merge)

1. **Diff the engines.** Compare your `ai_engine/` with this one. Classify each change: (a) internal only, (b) changes a
   §4 contract item, (c) changes predictions.
2. **Contract check (§4).** For every §4.3 column / §4.4 code your engine renamed, removed or added, adapt
   `platform/backend/app/pipeline.py: compute()` and `channel_columns()` only. If a column cannot be produced, the
   feature that uses it degrades: channel columns → incidents lose channel grouping (category / network grouping still
   work); references → "usual" values show "–"; `episode_id` must keep the `MER-…-E…` format or update `EPISODE_ID`.
3. **New anomaly types** → add them to `incidents.py: FAMILY`, `i18n.py: TYPES` (en + fr), `routers/anomalies.py: PRIMARY`.
4. **Changed explanation templates** → update `i18n.py` (`_FACTORS_FR`, `_HEAD`, `_HOLIDAY`, `_TAIL`, `_odds_fr`, `_REF_FR`)
   until `test_language.py::test_every_engine_explanation_translates_fully` passes.
5. **Model file.** Save the fitted model to `ai_engine/models/saved/ensemble.joblib` with the pinned scikit-learn, keep a
   `.predict(daily)` method and a `.dispersion` attribute (or change `pipeline.py:98`). Regenerate `ai_engine/y_pred_anomalies.csv`.
   **Do not refit on all data before saving**: here, a refit shifted the percentile references and dropped recall (13 of 31
   anomaly days) — the saved model must be the one whose threshold was tuned.
6. **Re-score and test.** `python -m app.cli run`, then the commands of §7. Update the model-number tests (§7 table) to the
   new values and record the change in `ai_engine/DECISION_LOG.md` (new D-entries, with "what would change our mind").
7. **Keep the invariants** (§11). Any merge that breaks one is wrong even if the tests pass.
8. **Likely conflict hotspots:** `ai_engine/data/daily_features.py` (reference logic: O-1), `ai_engine/models/statistical.py`
   (labels, templates, guards), `ai_engine/models/ensemble.py` (fusion, threshold), `platform/backend/app/pipeline.py`.

---

## 10. Changes since the last push (`341595b`), for the diff

- **Incidents + bank reports**: `incidents.py`, `reports.py`, `routers/reporting.py`, `models.py: Report` + 4 channel
  columns on `MerchantDay`, `db.py: add_missing_columns` (in-place schema upgrade), `pipeline.py: channel_columns()`,
  docs `BANK_REPORTING.md`, FR-13/FR-14.
- **EN/FR platform**: `i18n.py`, `frontend/src/i18n.tsx`, `fr.ts`, `scripts/check-i18n.mjs`, every page uses `t()`,
  API translates errors (`main.py` exception handler), FR-15.
- **Show loaded data only**: `routers/common.py` (`data_bounds`, `resolve_period`, `visible_previous_period`), overview /
  merchants / anomalies / reports adapted, `/api/predictions/history` removed, episodes clipped, run counters = loaded rows.
- **Pages**: Results and Incidents pages removed; incidents are on Reports with Excel / PDF download; Overview is the landing page.
- **Uploads**: history used only for merchants present in the uploaded file (`pipeline.py:93-94`).
- Fixed: corrupted characters on the Overview page; isolated channel alerts named after their channel.
- Test files `platform/test_data/` (test2/3/4 + expected outputs).
- **Real-time analysis (FR-16)**: see §6.3; new tables `live_source`, `live_state`, `live_fetches`; `transactions.source`
  column (file / live); `data_bounds` end = last transaction date; `pipeline._lock` shared by full runs and live refreshes;
  episode ids renumbered per merchant; `test_live.py`; `live_demo.xlsx` (14–27 Nov, same 36 merchants, 20 expected).

---

## 11. Invariants (never break)

1. Operational anomalies only: no "fraud" or similar wording anywhere (UI, API, reports, explanations, docs).
2. `masked_pan` / card data never stored, returned or logged.
3. No SATIM data sent to external AI services (data residency).
4. Predictions computed by code from the transaction file; `y_pred_anomalies.csv` never edited by hand; no hard-coded dates/merchants.
5. Everything runs inside the platform from the README (the IT team re-runs the pipeline to check reproducibility).
6. The platform shows only the loaded data (§5 decision).
7. Results are reported as measured; selection on cross-validation, test data report-only.

---

## 12. Glossary

| Term | Meaning |
|---|---|
| merchant-day | one merchant on one day: the unit the model scores (711 in the official test) |
| episode | consecutive anomalous days of one merchant |
| incident | anomalies grouped by a shared cause (channel / category / network) or one merchant's episode |
| reference / "usual" | the merchant's normal level for that day (28-day weekday-adjusted median, or peers) |
| near-miss | a merchant showing the incident's pattern below the alert threshold |
| monitoring period | the dates of the loaded file: the only dates the platform shows |
| snapshot | a generated report saved as-is; never changes after generation |
