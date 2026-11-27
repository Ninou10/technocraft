# Verification: requirement → implementation → evidence

Evidence = automated backend tests (`backend/tests`, **39 passed**), the end-to-end smoke run against the live
server, and the frontend type-check / production build. "Manual" = must be checked by a person in the browser.

| ID | Implementation | Evidence | Status |
|---|---|---|---|
| FR-01 Load + clean official files | `app/pipeline.py` → `ai_engine/data/cleaning.py` | pipeline run: 33,006 transactions, 2,601 merchant-days stored; `test_pipeline_run_recorded_and_serialized` | Met |
| FR-02 Inspect / filter merchants & transactions (merchant, period, category, channel) | `/api/merchants`, `/api/transactions`; global filter bar + Transactions page | `test_filters` | Met |
| FR-03 Monitoring dashboard (activity, value, rejections, change, breakdowns, anomalies, trends) | `/api/overview`; Overview page (KPIs with change vs previous period, daily trend, channel / category tables, priority list); per-merchant breakdown on the Merchants page | `test_overview_landing` | Met |
| FR-04 AI detection inside the backend | `app/pipeline.py` runs the frozen engine model (`ensemble.joblib`) | pipeline runs from CLI / admin button; `test_submission_equals_engine_output` | Met |
| FR-05 Score + criticality | `merchant_days.anomaly_score`, `episodes.criticality` | `test_anomaly_detail_has_full_explanation` | Met |
| FR-06 Explanation (merchant, period, indicator, observed vs reference, factors, plain text) | `/api/anomalies/{id}`; Anomaly page | `test_anomaly_detail_has_full_explanation` | Met |
| FR-07 Navigation overview → merchant → anomaly → transactions | links / row clicks on every page; transactions page reads merchant + period from the URL | `test_navigation_chain`; e2e deep link | Met |
| FR-08 Signals S1–S5 | engine types DROP_VOLUME, ATYPICAL_SURGE / SPIKE_AMOUNT, SPIKE_DECLINED, INTERRUPTION; all judged vs own history | `test_signals_s1_to_s5_surface` | Met |
| FR-09 Admin reruns pipeline, sees history | `POST/GET /api/admin/runs`; Administration page | `test_pipeline_run_recorded_and_serialized`, `test_analyst_cannot_use_admin_routes` | Met |
| FR-10 Submission download = engine output | `GET /api/admin/submission` | `test_submission_equals_engine_output` (identical flags, scores within 1e-4) | Met |
| FR-11 JWT access + refresh, roles, account management | `app/security.py`, `routers/auth.py`, `routers/admin.py` | `test_security.py` (13 tests) | Met |
| FR-12 Load data → pipeline → platform | `POST /api/admin/datasets` (CSV or Excel .xlsx converted to CSV, 50 MB limit, column / date / status / id checks, admin only) → pipeline scores it (official history = reference) → dashboard shows it; Load data page | `test_datasets.py` (invalid files rejected, analyst forbidden, upload → same predictions as the engine, Excel upload → identical predictions, corrupted / .xls rejected, switch back); live test through the dev server | Met |
| FR-13 Incidents | `app/incidents.py`, `GET /api/incidents`, `/api/incidents/{id}`; shown on the Reports page (incident detail at /reports/incidents/{id}) | `test_reporting.py` (Nov 5 e-commerce = one incident, all 54 anomalous merchant-days in exactly one incident, channel timeline + near-misses, chance coincidences not grouped); test2.xlsx: designed 10 Nov e-commerce outage grouped with exactly its 15 designed merchants, every single-merchant scenario kept separate | Met |
| FR-14 Bank reports | `app/reports.py`, `POST/GET /api/reports`, `/excel`, `/delete`; Reports page: download report as Excel or PDF, saved snapshots | `test_reporting.py` (snapshot, 711 merchant-days, no forbidden wording, Excel sheets, French report = same facts and numbers as English with French labels / Excel sheets, every anomaly type has text in both languages, unknown language rejected, analyst can generate but not delete, 401 without login) | Met |
| FR-15 Platform language | `frontend/src/i18n.tsx` + `fr.ts` (UI), `Accept-Language` sent on every request; `backend/app/i18n.py` (labels, engine explanations, errors) | `test_language.py` (every stored engine explanation / factor translated with no English left, French meta / anomaly / incident / prediction responses, French errors without leaking into English responses, report follows the platform language); `npm run check:i18n` fails the build if a UI string has no French entry or a translation drops a placeholder; live check through the dev server in both languages | Met |
| FR-16 Real-time analysis | `backend/app/live.py` (read, clean, refresh, change log, worker), `pipeline.apply_changes` (append + diff), `routers/live.py`; `frontend/src/live.ts` + scoped `useApi`; `pages/Settings.tsx` | `test_live.py` (admin only; password encrypted and never returned; connection errors explained in EN/FR; rows appended once, file rows and shown days unchanged, open day not scored, change log limited to the days concerned, no-change refresh keeps the version; incremental result == full run; failed refresh changes nothing; bad rows removed; no card number / token in the database file); replay of `live_demo.xlsx` day by day: 17/20 expected anomalies, 0 false alarms; e2e on the dev server: worker picked the rows up 6 s after saving | Met |
| FR-17 Live On / Off, file tested alone | `live.switch_on`, `live.live_view`, `live.switch_off_for_file`, `POST /api/live/switch`; `components/LiveSwitch.tsx` | `test_live.py::test_live_off_tests_a_file_alone_and_on_returns_to_the_live_view` (off: screen unchanged, refresh and Fetch now refused; test3 uploaded: only its 3 merchants / 891 transactions; on: official file + every bank row again; upload while on switches live off; audit entries); e2e on the dev server: test3 alone (891 tx), back on: 15,291 tx (file + 6,598 bank rows) | Met |
| NFR-01 Security | bcrypt; access JWT 15 min in memory; refresh JWT httpOnly + SameSite=Strict + path-scoped, rotated, reuse → family revoked; login rate limit; X-Requested-With on cookie endpoints; strict CORS; security headers + CSP; generic 500s; audit log | `test_security.py`; e2e: refresh after logout → 401 | Met |
| NFR-02 No card data | card number / token never stored (dropped in the pipeline) nor returned | `test_no_card_data_and_no_forbidden_wording` | Met |
| NFR-03 No "fraud" wording | engine explanations checked at generation; UI copy reviewed | `test_no_card_data_and_no_forbidden_wording` (every endpoint + every anomaly) | Met |
| NFR-04 Same predictions as the engine | pipeline uses the engine's own functions and model | `test_submission_equals_engine_output` | Met |
| NFR-05 Reliability | serialized runs (lock + 409), status recorded, atomic data replacement, validated inputs | `test_input_validation`, run history | Met |
| NFR-06 < 1 s per call | indexed SQLite, aggregates in SQL | `test_performance_under_one_second`; e2e 3–40 ms | Met |
| NFR-07 Usability / design | neutral palette, colour only for severity, overview first | **Manual review needed** | To review |
| NFR-08 Reproducibility | README, `.env.example`, pinned dependencies, CLI `init` | fresh `init` loads data in ~9 s | Met |
| NFR-09 Testability | 39 backend tests, frontend `tsc` + build | `pytest` 39 passed; `npm run build` OK | Met |

## Known limits of the MVP
* Two browser tabs refreshing the session at the exact same instant trigger the refresh-token reuse protection and
  sign both out (security over convenience).
* SQLite: fine for this dataset and a handful of users; switch `DATABASE_URL` to PostgreSQL for production.
* The anomaly list does not filter by payment channel (anomalies are per merchant-day); the channel filter applies to
  activity indicators and transactions.
* Recharts 2.x is in maintenance mode (works; upgrade to v3 later).
