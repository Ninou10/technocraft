# SATIM Payment Anomaly Intelligence – platform (MVP)

Full-stack monitoring platform around the AI engine (`../ai_engine`): FastAPI backend that runs the engine and
serves the data, React dashboard for SATIM analysts. Operational anomalies only – never fraud.

```
React (Vite, TS)  ──/api──►  FastAPI  ──►  SQLite (transactions, merchant-days, anomaly episodes, users, audit)
                                 │
                                 └── pipeline: official CSVs → ai_engine (clean → daily features → model) → database
```

## Run it

```bash
# 1. backend (Python 3.13)
cd platform/backend
pip install -r requirements.txt -r ../../ai_engine/requirements.txt
cp .env.example .env            # then set SECRET_KEY (32+ chars), ADMIN_USERNAME, ADMIN_PASSWORD
python -m app.cli init          # creates the database, the admin account, loads + scores the data (~10 s)

# 2a. production-like: one server for API + dashboard
cd ../frontend && npm install && npm run build
cd ../backend && uvicorn app.main:create_app --factory --port 8000      # open http://localhost:8000

# 2b. development: hot reload
uvicorn app.main:create_app --factory --reload --port 8000              # terminal 1 (backend)
cd ../frontend && npm run dev                                           # terminal 2 → http://localhost:5173
```

The official files are read from `ai_engine/data/raw/` (`X_train_transactions.csv`, `X_test_transactions.csv`,
`y_pred_template.csv`). Other commands: `python -m app.cli run` (re-score), `python -m app.cli create-user <name> <admin|analyst>`.

## Tests
```bash
cd platform/backend && python -m pytest -q      # 60 tests: security, roles, privacy, wording, filters, predictions,
                                                # datasets, incidents, reports, language, history never shown
cd platform/frontend && npm run build           # French translation check + type-check + production build
```

## Pages
| Page | Purpose |
|---|---|
| Overview (landing) | KPIs, daily activity + anomalies, "needs attention" list, channel / category breakdowns; change vs previous period only inside the loaded data |
| Anomalies | Episodes filtered by criticality, type, merchant, period, category |
| Anomaly | Plain-language explanation, observed vs usual values, contributing factors, model evidence, context chart |
| Merchants / Merchant | Status and indicators per merchant; daily activity vs usual level, rejection rate, channels, anomaly history |
| Reports | Incidents of the period (anomalies grouped by shared cause, ranked, owner + first step), download the report as Excel or PDF, saved report snapshots, incident detail |
| Transactions | Records filtered by merchant, period, category, channel, status (no card data) |
| Look ahead | 7-day forecast (spec E1) for the network, each category and each merchant, with 80% ranges, days to prepare for (holidays, busy / quiet days) and the backtest against two simple methods (`/api/forecast`, `app/forecast.py`) |
| Payment channels | Radar of the last 14 days, one line per channel, for all merchants or one category: which channel carries the value, grows, declines or has the lowest acceptance; a channel that moves against the others reaches the red 0.9 ring (the engine's alert level), a holiday stays inside (`/api/channels/radar`, `app/channels.py`) |
| Load data | Upload a new transactions file, CSV or Excel .xlsx (official columns) → validated → scored by the model → dashboard updated; switch between datasets (admin). On a switch the previous data's reports and acknowledgement clocks are removed and the operator statuses are **archived** (not shown, kept for the audit trail and the learned action choice) |
| Parameters | **Real-time analysis** (admin): connect the bank's transaction database, test it, choose the auto-refresh period; live status, *Fetch now*, *Analyse the day in progress now*, *Remove fetched data*, refresh history. New rows are cleaned, appended and scored; only the screens concerned re-render ([docs/REALTIME.md](docs/REALTIME.md)). Demo: `python platform/tools/live_feed.py --db platform/backend/var/bank.db --source platform/test_data/live_demo.xlsx` |
| Administration | Run the pipeline, download `y_pred_anomalies.csv`, manage accounts, audit trail (admin only) |

## Security design
* Passwords: bcrypt. Login rate limit: 5 failures / 15 min per username. Generic error messages.
* Access token: JWT (HS256), 15 min, kept in memory by the browser (never in storage).
* Refresh token: JWT, 7 days, httpOnly + SameSite=Strict cookie limited to `/api/auth`, rotated on every use;
  re-using an old refresh token revokes the whole session family. Logout and account deactivation revoke sessions.
* Cookie endpoints require `X-Requested-With`; CORS limited to the configured origin; CSP and security headers;
  roles checked server-side on every admin route; inputs validated (dates, ids, enums, page sizes); audit log.
* Card numbers / tokens are dropped by the pipeline and never stored or returned.

* The platform shows only the loaded data: history is the engine's reference, never displayed.
* EN / FR: switch at the top right; the whole platform, reports and API errors follow it.

Requirements: `docs/REQUIREMENTS.md` · verification matrix: `docs/VERIFICATION.md` · bank reporting: `docs/BANK_REPORTING.md`
· merge / handoff guide: `../README.md`.
