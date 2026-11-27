# Platform requirements (MVP)

Source: *TechnoCraft 2026 – SATIM Participant Specification* (sections in brackets).
Scope of the MVP: the integrated platform (backend + dashboard) around the **baseline AI engine**
(`ai_engine/`, frozen). Extensions (E1–E4) come after the MVP.

## Users
| Role | Needs (first 10 seconds) | Platform role |
|---|---|---|
| SATIM monitoring analyst | What is wrong right now, where, how serious | `analyst` (read) |
| Operations lead / admin | Same + rerun the pipeline, export predictions, manage accounts | `admin` |

## Functional requirements
| ID | Requirement | Spec |
|---|---|---|
| FR-01 | Load the official transaction files, clean them with the engine's rules and store them | §3 Data management, §4 |
| FR-02 | Inspect merchants and transactions, filtered by merchant, period, category and payment channel | §3 Data management |
| FR-03 | Landing dashboard: transaction activity, value, rejections, change vs the previous period, breakdown by merchant / channel / category, detected anomalies, trend charts | §3 Activity monitoring, B2 |
| FR-04 | AI detection runs inside the backend pipeline (no static notebook output) | §2, §3.3 |
| FR-05 | Every anomaly has a continuous score and a criticality level | §3 Anomaly detection |
| FR-06 | Every anomaly shows merchant, period, indicator, observed vs historical reference, contributing factors, plain-language explanation | §3 Explanation, B4 |
| FR-07 | Navigation: network overview → merchant detail → anomaly + explanation → transaction records | §3 Navigation |
| FR-08 | Signals S1–S5 surfaced (drop, surge, rejection rise, interruption, atypical vs own history) | §3.1 |
| FR-09 | Admin reruns the pipeline from the platform and sees the run history | §3.3, §6.3 |
| FR-10 | Admin downloads `y_pred_anomalies.csv` computed by the backend, identical to the engine's submission | §6.3 |
| FR-11 | Authentication with access + refresh JWT; roles `admin` / `analyst`; admin manages accounts | NFR security |
| FR-12 | **Load data → run it through the pipeline → show it in the platform.** An admin loads a transactions file (CSV or Excel .xlsx) from the UI; the platform validates it, runs it through the same pipeline as the official data (cleaning → daily features → AI model → explanations), and every page then shows the new data. Acceptance: (a) upload from the *Load data* page; (b) invalid files rejected with a clear reason; (c) the pipeline runs automatically and its progress is visible; (d) the dashboard, anomalies, merchants, transactions and export show the loaded data, labelled with its file name; (e) the official test data can be restored at any time | user request, §3 Data management |
| FR-13 | **Incidents: group anomalies by shared cause.** Anomalous merchant-days of the same days are compared with all merchants; a shared factor (payment channel, category, anomaly type) is kept only if >= 3 merchants share it, at >= 2x the usual anomaly rate, with a chance below 1 in 1,000. Each anomaly belongs to exactly one incident; near-misses (same pattern below the threshold) are listed; each incident has an owner and a first step. See `docs/BANK_REPORTING.md` | extension E3 Bank reporting, user request |
| FR-14 | **Bank reports.** Period report and single-incident report, **in the platform language (English or French, FR-15)**, generated from a fixed template filled with computed numbers (no free AI text, forbidden wording checked), stored as immutable snapshots (author, date, data source), viewable, printable / PDF, Excel export; admins may delete a snapshot | extension E3, user request |
| FR-15 | **Platform language: English or French.** An EN / FR switch (sidebar and sign-in page, remembered per browser) changes the whole platform: every screen, number and date format, anomaly type names, the AI engine's explanations and contributing factors (exact template-by-template translation), indicators, incidents, error messages, and the language of new reports. Saved reports keep the language they were generated in | user request |
| FR-16 | **Real-time analysis.** In **Parameters** an administrator connects the bank's transaction database (SQLite / PostgreSQL / MySQL, read-only, password encrypted), tests the connection and chooses the auto-refresh period (10 s - 1 h). At each period the platform reads the new rows, cleans them with the engine's rules, **adds them to the existing transactions without removing any**, re-scores, and stores only what changed; a day is scored once complete. Each screen re-fetches and re-renders only when a change concerns its data (topic, period, merchant, category) - see docs/REALTIME.md | user request |
| FR-17 | **Live On / Off; a file tested alone.** Admins switch live analysis off and on (top bar + Parameters). Off: the bank is not read and the screen is unchanged; a file uploaded or activated next is analysed **on its own** (no bank rows, no other file); uploading while live is on switches it off. On: back to the live view (the data the feed runs on + every bank row read), then catch up | user request |

## Non-functional requirements
| ID | Requirement |
|---|---|
| NFR-01 Security | Passwords hashed (bcrypt); short-lived access JWT (15 min) kept in memory; refresh JWT in an httpOnly, SameSite=Strict cookie, rotated on every use, reuse detection revokes the whole session family; login rate limiting; role checks on every admin route; strict CORS; security headers; no stack traces in responses |
| NFR-02 Privacy | Card numbers (`masked_pan`) and card tokens are never stored by the platform nor returned by any endpoint |
| NFR-03 Wording | "Fraud" (and related terms) never appears in the UI, API responses or explanations | 
| NFR-04 Correctness | Platform predictions equal the engine's (`ai_engine/y_pred_anomalies.csv`) |
| NFR-05 Reliability | Pipeline runs are serialized (one at a time), recorded with status and counts; a failed run keeps the previous data; input validated (dates, ids, pagination limits) |
| NFR-06 Performance | Every dashboard call < 1 s on the full dataset (~33k transactions, ~2.6k merchant-days) |
| NFR-07 Usability | Overview readable in 10 seconds; consistent, low-colour professional design; colour used only for severity |
| NFR-08 Reproducibility | Runs locally from the README; configuration via `.env`; pinned dependencies |
| NFR-09 Testability | Automated backend tests for auth, roles, privacy, wording, filters and prediction equality |

## Traceability
Filled in `docs/VERIFICATION.md` after implementation (requirement → code → test / evidence).
