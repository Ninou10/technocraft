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
cd platform/backend && python -m pytest -q      # 39 tests: security, roles, privacy, wording, filters, predictions
cd platform/frontend && npm run build           # type-check + production build
```

## Pages
| Page | Purpose |
|---|---|
| Overview | KPIs with change vs previous period, daily activity + anomalies, "needs attention" list, channel / category breakdowns |
| Anomalies | Episodes filtered by criticality, type, merchant, period, category |
| Anomaly | Plain-language explanation, observed vs usual values, contributing factors, model evidence, context chart |
| Merchants / Merchant | Status and indicators per merchant; daily activity vs usual level, rejection rate, channels, anomaly history |
| Daily results | The model's answer per merchant per day (the 711 rows of y_pred_anomalies.csv for the official test), from payments → merchant-days → anomalous |
| Transactions | Records filtered by merchant, period, category, channel, status (no card data) |
| Load data | Upload a new transactions file, CSV or Excel .xlsx (official columns) → validated → scored by the model → dashboard updated; switch between datasets (admin) |
| Administration | Run the pipeline, download `y_pred_anomalies.csv`, manage accounts, audit trail (admin only) |

## Security design
* Passwords: bcrypt. Login rate limit: 5 failures / 15 min per username. Generic error messages.
* Access token: JWT (HS256), 15 min, kept in memory by the browser (never in storage).
* Refresh token: JWT, 7 days, httpOnly + SameSite=Strict cookie limited to `/api/auth`, rotated on every use;
  re-using an old refresh token revokes the whole session family. Logout and account deactivation revoke sessions.
* Cookie endpoints require `X-Requested-With`; CORS limited to the configured origin; CSP and security headers;
  roles checked server-side on every admin route; inputs validated (dates, ids, enums, page sizes); audit log.
* Card numbers / tokens are dropped by the pipeline and never stored or returned.

Requirements: `docs/REQUIREMENTS.md` · verification matrix: `docs/VERIFICATION.md`.
