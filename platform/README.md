# Platform: developer notes

The platform is the FastAPI backend and the React frontend that run the AI engine (`../ai_engine`) and serve the
dashboard. Installation, usage, configuration and troubleshooting are in the main guide, `../README.md`. This file
is for developers who change the platform's code.

## Backend (`backend/app/`)

| Module | Role |
|---|---|
| `main.py` | Application factory: security headers, error translation, routers, first administrator, first data load, built frontend. |
| `config.py` | Settings from `backend/.env` or environment variables. |
| `db.py`, `models.py` | Database engine, sessions, tables. New columns are added automatically to an existing database at start-up. |
| `security.py` | Password hashing, JWT access and refresh tokens, sign-in rate limit, role checks. |
| `pipeline.py` | The only module that calls the AI engine: clean, daily features, detection, priority, episodes, incidents, rules, clusters, then storage. Also the incremental update used by live analysis. |
| `live.py` | Real-time analysis: reads new rows from the bank database, then calls the pipeline. |
| `recommend.py` | Recommendation for every queue item: action, owner, deadline, reasons, message, recovery status. |
| `smart_recs.py` | Learned cause (diagnosis model), action choice learned from operator feedback, cost of waiting. |
| `ops_loop.py` | Operator actions (acknowledge, done, not relevant) and escalation clocks. |
| `incidents.py` | Groups anomalous merchant-days that share a statistically significant pattern. |
| `cluster_report.py`, `report_templates.py`, `reports.py` | Root-cause clusters and reports (fixed templates filled with numbers, Excel export, snapshots). |
| `forecast.py` | 7-day forecast with calibrated ranges and a rolling backtest. |
| `channels.py` | Payment channels radar. |
| `i18n.py` | English and French wording, translation of the engine's explanations and of API errors. |
| `cli.py` | `python -m app.cli init`, `run`, `create-user`. |
| `routers/` | One module per API area; `common.py` holds the shared period and filter helpers. |

## Frontend (`frontend/src/`)

| Path | Role |
|---|---|
| `main.tsx`, `App.tsx` | Entry point and routes. |
| `components/Layout.tsx` | Menu, top bar with filters, live status and language switch. |
| `components/Recommendation.tsx` | Recommendation card, status chips, operator buttons. |
| `components/charts.tsx`, `components/ui.tsx` | Shared charts and interface elements (cards, badges, KPI tiles). |
| `pages/` | One file per screen. |
| `api.ts`, `hooks.ts`, `context.tsx` | API calls with token refresh, data loading hook, signed-in user and filters. |
| `live.ts` | Polls the live status and reloads only the screens concerned by a change. |
| `i18n.tsx`, `fr.ts` | Translation function `t()` and the French texts. |
| `types.ts`, `format.ts`, `styles.css` | Shared types, number and date formats, styles (SATIM design tokens at the top). |

## Rules to keep

1. The engine is called only from `pipeline.py`. Screens read stored results; they never recompute detection.
2. The platform shows only the loaded data. The training history is the merchants' reference and is never displayed.
3. Card numbers never reach the database, the API or the logs.
4. No text says or suggests fraud. Explanations, recommendations and reports are templates filled with numbers; a
   check rejects forbidden words.
5. Every interface text goes through `t("English text")` with its French version in `fr.ts`. `npm run build` fails
   when a translation is missing.
6. No transaction data is sent to an external service.

## Adding a feature

- A new API endpoint: add a router in `backend/app/routers/`, register it in `main.py`, protect it with
  `get_current_user` (or `require_admin`), and add tests in `backend/tests/`.
- A new screen: add a page in `frontend/src/pages/`, its route in `App.tsx`, its menu entry in
  `components/Layout.tsx`, and its French texts in `fr.ts`.
- A new anomaly type from the engine: add it to `incidents.py` (family), `i18n.py` (English and French label) and
  `routers/anomalies.py` (primary indicator).

## Security design

- Passwords hashed with bcrypt; 5 failed sign-ins per username within 15 minutes are blocked; generic error messages.
- Access token: JWT (HS256), 15 minutes, kept in memory by the browser.
- Refresh token: JWT, 7 days, httpOnly and SameSite=Strict cookie limited to `/api/auth`, rotated on every use;
  reusing an old one revokes the whole session. Sign-out and account deactivation revoke sessions.
- Cookie endpoints require the `X-Requested-With` header; CORS limited to the configured origins;
  Content-Security-Policy and other security headers; roles checked on every administrator route; inputs validated;
  audit trail of sensitive actions.

## Tests

```bash
cd backend && python -m pytest -q     # backend test suite (needs the official data files)
cd frontend && npm run build          # translations, type check, production build
```

Further reading: `docs/REQUIREMENTS.md` (requirements), `docs/VERIFICATION.md` (requirement to code to test),
`docs/BANK_REPORTING.md` (incidents and reports), `docs/REALTIME.md` (real-time analysis).
