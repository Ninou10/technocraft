# SATIM Payment Anomaly Intelligence

A web platform that monitors merchants' card-payment activity, detects operational anomalies with an AI engine,
explains each anomaly in plain language and recommends what to do next. Built for the TechnoCraft 2026 hackathon
(ENSIA x SATIM, 26-28 November 2026).

The platform deals with operational anomalies only: outages, rejection spikes, drops and surges in activity,
channel failures. Nothing in it is treated, labelled or worded as fraud.

## Contents

1. [What the platform does](#1-what-the-platform-does)
2. [Architecture](#2-architecture)
3. [Repository structure](#3-repository-structure)
4. [Installation and first run](#4-installation-and-first-run)
5. [Using the platform](#5-using-the-platform)
6. [Data workflow](#6-data-workflow)
7. [The AI engine](#7-the-ai-engine)
8. [Real-time analysis](#8-real-time-analysis)
9. [Tests and verification](#9-tests-and-verification)
10. [Configuration](#10-configuration)
11. [API summary](#11-api-summary)
12. [Security and privacy](#12-security-and-privacy)
13. [Troubleshooting](#13-troubleshooting)
14. [Documentation map](#14-documentation-map)
15. [Glossary](#15-glossary)

---

## 1. What the platform does

| Capability | Description |
|---|---|
| Data management | Loads, validates and cleans transaction files (CSV or Excel); filters by merchant, period, category and channel. |
| Activity monitoring | Dashboard of payments, accepted value, rejection rate and anomalies, with daily trends and breakdowns. |
| Anomaly detection | AI engine scoring every merchant-day; each anomaly gets a continuous score, a priority score from 0 to 100 and a criticality level (Critical, High, Medium, Low). |
| Explanation | Observed value against the merchant's usual level, contributing factors and a plain-language explanation for every anomaly. |
| Recommendations | For every anomaly: what to do, who acts, the deadline, the suggested cause, the money at stake, and a ready-to-send message. Operators acknowledge or close items; an item is resolved only when the data shows normal activity again. |
| Root-cause reports | Anomalies that share a pattern are grouped; reports can be downloaded as PDF or Excel. |
| Look ahead | 7-day forecast of activity for the network, each category and each merchant, with 80% ranges. |
| Payment channels | Radar of the last days per payment channel, showing which channel carries the value, grows, declines or behaves unusually. |
| Real-time analysis | Connects to a bank transaction database and analyses new transactions automatically. |
| Languages | English and French throughout, including reports and error messages. |

---

## 2. Architecture

```
  Browser (React 18, TypeScript, Vite; English / French)
     |
     |  HTTPS / JSON on /api/*  (JWT access token in memory, refresh token in an httpOnly cookie)
     v
  Backend (FastAPI, Python 3.13)                         platform/backend/app/
     |-- routers/        one module per API area (auth, overview, anomalies, recommendations, reports, live, ...)
     |-- pipeline.py     the only module that calls the AI engine: clean -> daily features -> detect -> store
     |-- recommend.py, smart_recs.py, ops_loop.py         recommendations, learned cause, operator actions
     |-- incidents.py, reports.py, report_templates.py    grouping and reports (PDF via the browser, Excel)
     |-- forecast.py, channels.py                         7-day forecast, payment channels radar
     |-- live.py         real-time connection to a bank database
     |-- i18n.py         English / French texts
     |
     |  SQLAlchemy
     v
  SQLite database (platform/backend/var/app.db)
     transactions, merchant-days, episodes, incidents, recommendations and operator actions,
     users, audit trail, datasets, pipeline runs, reports, live connection state

  AI engine (Python package imported by the backend)      ai_engine/
     data/cleaning.py          cleaning rules (duplicates, invalid amounts, card numbers removed)
     data/daily_features.py    one row per merchant-day, with the merchant's usual level as reference
     models/                   statistical engine, logistic regression, autoencoder, ensemble,
                               priority score, rules, anomaly catalog, merchant life cycle, cause diagnosis
     clustering/               groups anomalies that share a pattern (root causes)
     models/saved/*.joblib     the trained models loaded by the platform
```

Design principles:

- The engine runs inside the platform. Every number on screen is computed by the backend from the transaction data;
  nothing is pasted from a notebook.
- The platform shows only the loaded data. The history in the training file is used as the merchants' reference
  ("usual level") but is never displayed.
- Texts shown to users (explanations, recommendations, reports) are fixed templates filled with computed numbers.
  No external AI service is called.

---

## 3. Repository structure

```
technocraft/
  README.md                   this guide
  ai_engine/                  AI engine (detection, scoring, explanations)
    data/                     cleaning, daily features, anomaly injection for training, splits, EDA notebooks
      raw/                    official data files (transaction files are not committed, see section 4)
    models/                   detection layers, ensemble, priority, rules, catalog, life cycle, diagnosis
      saved/                  trained models (ensemble, priority, diagnosis)
    clustering/               root-cause grouping of anomalies
    audit/                    evaluation scripts and their results, cited as evidence in the decision log
    outputs/                  results of the last run (predictions, episodes, incidents, metrics, figures)
    tests/                    engine checks (leakage, reproducibility, priority rules, clustering)
    notebooks/                results notebook
    train.py, train_priority.py, train_diagnosis.py, run.py
    y_pred_anomalies.csv      the submitted predictions (711 merchant-days)
    DECISION_LOG.md           every major choice: options, decision, evidence, what would change our mind
  platform/
    backend/                  FastAPI application
      app/                    application code (routers/ holds the API endpoints)
      tests/                  backend test suite (pytest)
      requirements.txt
      .env.example            configuration template
    frontend/                 React application
      src/pages/              one file per screen
      src/components/         layout, charts, recommendation card, shared UI
      src/fr.ts               French translations (checked at build time)
    docs/                     requirements, verification matrix, bank reporting, real-time design
    test_data/                extra test files with known answers, and the live demo file
    tools/live_feed.py        simulated bank database for the real-time demo
  docs/
    business/                 business pack (B1 to B4) and extension justifications
    anomaly_types/            catalog of every anomaly type, and the list of their names
    ui/                       design brief (SATIM identity, interface patterns)
```

---

## 4. Installation and first run

### 4.1 Requirements

- Python 3.13
- Node.js 20 or later (with npm)
- Git
- The official data files: `X_train_transactions.csv`, `X_test_transactions.csv`, `y_pred_template.csv`

The trained models are saved with scikit-learn 1.9.1; the exact versions in `ai_engine/requirements.txt` must be
installed for them to load.

### 4.2 Get the code and the data

```bash
git clone https://github.com/Ninou10/technocraft.git
cd technocraft
git checkout final
```

Copy the three official files into `ai_engine/data/raw/` (the labels file `y_train_labels.csv` is already there).
The transaction files are never committed because they contain masked card numbers.

### 4.3 Backend

Windows (PowerShell):

```powershell
cd platform\backend
python -m venv .venv
.venv\Scripts\Activate.ps1
pip install -r requirements.txt -r ..\..\ai_engine\requirements.txt
copy .env.example .env
```

macOS / Linux:

```bash
cd platform/backend
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt -r ../../ai_engine/requirements.txt
cp .env.example .env
```

Edit `.env` and set at least:

- `SECRET_KEY`: a random string of 32 characters or more. One way to create it:
  `python -c "import secrets; print(secrets.token_urlsafe(48))"`
- `ADMIN_USERNAME` and `ADMIN_PASSWORD`: the first administrator account.

Then create the database, the administrator account, and analyse the official data (about 15 seconds):

```bash
python -m app.cli init
```

The command prints a summary such as
`run 1: success | transactions 8723 | merchant-days 711 | anomalous days 61 | episodes 38 | ok`.

### 4.4 Frontend

```bash
cd ../frontend
npm install
npm run build
```

`npm run build` also checks that every interface text has a French translation and type-checks the code.

### 4.5 Start the platform

From `platform/backend`, with the virtual environment active:

```bash
python -m uvicorn app.main:create_app --factory --port 8000
```

Open http://localhost:8000 and sign in with the administrator account from `.env`.

### 4.6 Development mode (optional)

Run the backend with automatic reload and the frontend development server in two terminals:

```bash
# terminal 1, in platform/backend
python -m uvicorn app.main:create_app --factory --reload --port 8000

# terminal 2, in platform/frontend
npm run dev
```

Open http://localhost:5173. The development server forwards `/api` calls to port 8000.

### 4.7 Other commands

| Command (in `platform/backend`) | Purpose |
|---|---|
| `python -m app.cli run` | Re-run the AI engine on the active data and replace the stored results. |
| `python -m app.cli create-user <name> <admin\|analyst>` | Create an account (the password is asked interactively, 10 characters or more). |

---

## 5. Using the platform

### 5.1 Screen layout

- The menu on the left is grouped into Monitor, Data, and Data & settings (administrators only).
- The bar at the top holds the filters (period, merchant category, payment channel), the live status, and the
  English / French switch.
- There are two roles. Analysts use every monitoring screen. Administrators can also load data, connect the live
  database and manage accounts.

### 5.2 Screens

| Screen | Menu | What it is for |
|---|---|---|
| Overview | Monitor | Key figures for the period (payments, accepted value, rejection rate, anomalies), the top of the priority queue, daily activity with network incidents marked, breakdowns by channel and category. |
| Anomalies | Monitor | Every anomaly in priority order, with the share of each criticality level. Filter by level, type, merchant and status, and set the status of each anomaly. |
| Anomaly detail | (open an anomaly) | What happened (observed against usual values, contributing factors, explanation), the recommendation card, the suggested cause, the activity chart around the anomaly, and the day-by-day detail. |
| Look ahead | Monitor | Forecast of the next 7 days for the network, each category and each merchant, with 80% ranges, days to prepare for, and how accurate the forecast has been in the past. |
| Payment channels | Monitor | Radar of the recent days per payment channel, for all merchants or one category, and a categories by channels view. A channel that reaches the red ring behaves unusually compared with the others. |
| Merchants | Monitor | Status of every merchant, and per merchant its activity against its usual level, rejection rate, channels, anomalies and life-cycle signals (new merchant, risk of stopping). |
| Reports | Data | Root causes of the period (anomalies grouped by a shared pattern). Download a report as PDF or Excel; saved reports are kept as snapshots. |
| Transactions | Data | The transaction records, filtered by merchant, period, category, channel and status. Card numbers are never shown. |
| Anomaly types | Data | Reference list of every anomaly type the platform detects and what it means. |
| Load data | Data & settings | Upload a transactions file and switch between datasets (see 5.4). |
| Live monitoring | Data & settings | Connect the bank's transaction database and choose the refresh period (see section 8). |
| Administration | Data & settings | Re-run the engine, download `y_pred_anomalies.csv`, manage accounts, read the audit trail. |

### 5.3 Typical workflow for an analyst

1. Open the Overview. The "top of the priority queue" lists what needs attention first.
2. Open Anomalies to see the full list in priority order, then open an anomaly.
3. Read what happened and the recommendation card. It states the action, who acts (SATIM operations, the acquiring
   bank, merchant relations), the deadline, why, and the most likely cause.
4. Copy the message to send if the action involves a bank or a merchant.
5. Set the status: Acknowledge when the item is taken in charge, Mark as done when the action is completed, or Not
   relevant (a reason is required).
6. Follow the recovery status. An item becomes Resolved only when the merchant's data shows normal activity again;
   marking it as done does not close it.
7. Use Reports to send a root-cause report to a bank or to management. "Download report (PDF)" opens the browser's
   print window: choose "Save as PDF" as the destination.

### 5.4 Loading another data file (administrators)

1. Open Load data and choose a CSV file or an Excel workbook (first sheet), at most 50 MB.
2. The file must contain the official columns: `merchant_id`, `masked_pan`, `transaction_date`, `amount`,
   `payment_channel`, `transaction_status`, `merchant_category`.
3. The file is refused, with the reason, if a column is missing, if it has no rows, if more than 5% of the dates
   cannot be read, if a transaction status is unknown, or if fewer than 95% of the merchant ids look like `MER-1234`.
4. An accepted file becomes the active dataset and is analysed in the background (a few seconds); every screen then
   shows the new data. The official test file can be activated again at any time.
5. When the active data changes, the previous data's saved reports are removed and the operator statuses are
   archived: they are no longer shown, but they stay in the audit trail.

Test files with known expected results are provided in `platform/test_data/` (see its README).

---

## 6. Data workflow

What happens when data is loaded (official files at first start, an uploaded file, or new live transactions):

1. **Validation.** The file is checked as described in 5.4.
2. **Cleaning** (`ai_engine/data/cleaning.py`). Duplicates are removed, invalid amounts are handled, and card numbers
   are replaced by a one-way token used only for counting distinct cards.
3. **History.** The training file's history of the merchants present in the new data is added before the new period,
   so each merchant is compared with its own usual level. Merchants with little history are compared with merchants
   of the same category.
4. **Daily features** (`ai_engine/data/daily_features.py`). One row per merchant-day: counts, rates, amounts, longest
   silence, channel mix, and the usual level for that weekday.
5. **Detection** (`ai_engine/models/ensemble.py`). Statistical engine and logistic regression combined; the result is
   `is_anomaly` and `anomaly_score` for every merchant-day.
6. **After detection**, without changing the detection result: priority score and criticality, episodes, network
   incidents, business rules, anomaly catalog, merchant life cycle, root-cause clusters.
7. **Storage.** Everything is written to the database in one transaction; a failed run keeps the previous results.
8. **Screens.** Every page reads the stored results for the loaded period only.

---

## 7. The AI engine

The engine can also be used on its own, without the platform. From `ai_engine/`:

```bash
python run.py                  # score X_test_transactions.csv -> y_pred_anomalies.csv and outputs/ (about 10 s)
python tests/run_checks.py     # 15 checks: no leakage, test labels never used, reproducibility, priority rules
```

- `run.py` reproduces the submitted `y_pred_anomalies.csv` exactly from the official files.
- Retraining (`python train.py --force`, then `train_priority.py` and `train_diagnosis.py`) rebuilds the models.
  Retraining changes the results, so the saved models in `models/saved/` are the ones that produced the submission.

Results on the real labelled data (the last part of the labelled period, never used for training or selection):

| Measure | Value |
|---|---|
| Anomalous merchant-days found | 28 of 31 |
| False alarms | 0 (on 354 normal merchant-days) |
| Precision / recall / F1 | 1.00 / 0.90 / 0.95 |
| Episodes found | 7 of 7, no false episode |
| PR-AUC / ROC-AUC | 0.951 / 0.986 |

On the official test period (25 October to 13 November 2026, unlabelled), the engine flags 61 of 711
merchant-days, in 38 episodes. Full details, the rejected alternatives and the known blind spots are in
`ai_engine/README.md` and `ai_engine/DECISION_LOG.md`.

---

## 8. Real-time analysis

The platform can read new transactions from the bank's database and analyse them automatically.

1. Open Live monitoring (administrators).
2. Enter the database connection: SQLite file, PostgreSQL or MySQL / MariaDB (read-only access is enough; the password
   is stored encrypted), the table name and a column that grows with each new row (for example an id). SQLite works
   out of the box; PostgreSQL needs `pip install psycopg2-binary` and MySQL needs `pip install pymysql`.
3. Use "Test connection", choose the refresh period, save, and switch live analysis on.
4. At each refresh, new rows are cleaned, analysed and added; only the screens concerned are updated. A day is
   analysed once it is complete. "Fetch now" refreshes immediately.

Demo with a simulated bank database (one day of data every 15 seconds), from the repository root:

```bash
python platform/tools/live_feed.py --db platform/backend/var/bank.db --source platform/test_data/live_demo.xlsx
```

Then connect the SQLite file `platform/backend/var/bank.db` (table `transactions`, column `id`) in Live monitoring.
The design is described in `platform/docs/REALTIME.md`.

---

## 9. Tests and verification

| Command | What it checks | Duration |
|---|---|---|
| `cd platform/backend && python -m pytest -q` | 117 backend tests: security, roles, privacy, wording, API, datasets, reports, language, live analysis, recommendations, forecast, channels | about 2 min |
| `cd platform/frontend && npm run build` | French translations complete, TypeScript types, production build | about 10 s |
| `cd ai_engine && python tests/run_checks.py` | 15 engine checks (leakage, test labels never used, reproducibility, priority rules) | about 10 min |
| `cd ai_engine && python run.py` then `git diff --quiet y_pred_anomalies.csv` | The submission is reproduced byte for byte | about 10 s |

The backend tests and engine checks need the official data files in `ai_engine/data/raw/`.

---

## 10. Configuration

Settings are read from `platform/backend/.env` (template: `.env.example`) or from environment variables.

| Setting | Default | Meaning |
|---|---|---|
| `SECRET_KEY` | none (required) | Signs the sign-in tokens; 32 characters or more. |
| `ADMIN_USERNAME`, `ADMIN_PASSWORD` | none | First administrator, created by `init` when no account exists yet. |
| `ACCESS_TOKEN_MINUTES` | 15 | Lifetime of the access token. |
| `REFRESH_TOKEN_DAYS` | 7 | Lifetime of the refresh token (sign-in session). |
| `CORS_ORIGINS` | `["http://localhost:5173"]` | Origins allowed to call the API (development server). |
| `COOKIE_SECURE` | false | Set to true when the platform is served over HTTPS. |
| `DATABASE_URL` | `sqlite:///platform/backend/var/app.db` | Database location. |
| `RAW_DATA_DIR` | `ai_engine/data/raw` | Folder of the official data files. |
| `AUTO_INGEST` | true | Analyse the official data automatically at start-up when the database is empty. |
| `LIVE_WORKER` | true | Run the real-time refresh in the background. |

---

## 11. API summary

All endpoints are under `/api` and require a signed-in user, except sign-in and health. Endpoints under
`/api/admin` require the administrator role. Texts follow the `Accept-Language` header (`en` or `fr`).

| Area | Endpoints |
|---|---|
| Authentication | `POST /auth/login`, `POST /auth/refresh`, `POST /auth/logout`, `GET /auth/me` |
| Monitoring | `GET /meta`, `GET /overview`, `GET /merchants`, `GET /merchants/{id}`, `GET /transactions` |
| Anomalies | `GET /anomalies`, `GET /anomalies/{id}`, `GET /queue`, `GET /queue/{id}`, `GET /rules` |
| Recommendations | `GET /recommendations`, `GET /recommendations/{id}`, `POST /recommendations/{id}/state` |
| Reports | `GET /incidents`, `GET /incidents/{id}`, `GET /clusters`, `GET /reports`, `POST /reports`, `GET /reports/{id}`, `GET /reports/{id}/excel`, `POST /reports/{id}/delete` |
| Forecast and channels | `GET /forecast`, `GET /channels/radar`, `GET /channels/categories` |
| Predictions | `GET /predictions` |
| Real-time | `GET /live/status`, `GET /live/config`, `POST /live/config`, `POST /live/test`, `POST /live/switch`, `POST /live/fetch`, `POST /live/close-day`, `POST /live/reset`, `GET /live/fetches` |
| Administration | `GET /admin/datasets`, `POST /admin/datasets`, `POST /admin/datasets/{id}/activate`, `GET /admin/runs`, `POST /admin/runs`, `GET /admin/submission`, `GET /admin/users`, `POST /admin/users`, `GET /admin/audit` |
| Health | `GET /health` |

---

## 12. Security and privacy

- Passwords are hashed with bcrypt. Five failed sign-ins within 15 minutes block the account temporarily.
- The access token lives 15 minutes in the browser's memory only. The refresh token is an httpOnly, SameSite=Strict
  cookie, rotated on every use; reusing an old one ends the whole session.
- Roles are checked on the server for every administrator endpoint. Inputs are validated (dates, ids, page sizes).
- Responses carry security headers (Content-Security-Policy, X-Frame-Options, X-Content-Type-Options,
  Referrer-Policy). Every sensitive action is written to the audit trail.
- Card numbers are removed during cleaning: they are never stored, returned or logged.
- No transaction data is sent to any external service. Explanations and reports are produced by the platform itself.
- The live database password is stored encrypted and the connection is read-only.

---

## 13. Troubleshooting

| Problem | Solution |
|---|---|
| The screens say the data is being prepared, or stay empty | The official files are missing from `ai_engine/data/raw/`, or the first analysis has not run. Add the files, then run `python -m app.cli run`. |
| The model fails to load | Install the exact versions from `ai_engine/requirements.txt` (the models are saved with scikit-learn 1.9.1). |
| PowerShell refuses to run `Activate.ps1` | Run `Set-ExecutionPolicy -Scope CurrentUser RemoteSigned` once, or skip activation and call `.venv\Scripts\python.exe` directly. |
| Port 8000 is already in use | Start the backend on another port, for example `--port 8080`, and open that port. |
| Sign-in fails after changing `ADMIN_PASSWORD` | The administrator is created only once, when no account exists. Create a new account with `python -m app.cli create-user`, or delete `platform/backend/var/app.db` and run `init` again. |
| A page looks outdated after an update | Run `npm install` then `npm run build` in `platform/frontend`, restart the backend, and reload the page with Ctrl+F5. |
| "Download report (PDF)" shows a print window | This is expected: choose "Save as PDF" as the destination. |

---

## 14. Documentation map

| Document | Content |
|---|---|
| `ai_engine/README.md` | The AI engine in detail: layers, training, evaluation, blind spots. |
| `ai_engine/DECISION_LOG.md` | Every major decision with options, evidence and what would change it. |
| `ai_engine/audit/` | Evaluation scripts and results cited by the decision log. |
| `ai_engine/clustering/README.md` | How anomalies are grouped into root causes. |
| `platform/README.md` | Platform notes for developers. |
| `platform/docs/REQUIREMENTS.md` | Functional and non-functional requirements. |
| `platform/docs/VERIFICATION.md` | Requirement to code to test matrix. |
| `platform/docs/BANK_REPORTING.md` | Incidents and bank reports. |
| `platform/docs/REALTIME.md` | Real-time analysis design. |
| `platform/test_data/README.md` | Test files and their expected results. |
| `docs/business/B1_anomaly_taxonomy_impact_matrix.md` | B1: anomaly taxonomy and impact matrix. |
| `docs/business/BUSINESS.md` | B2 users and decisions, B3 value case, B4 explanation standard. |
| `docs/business/E3_next_best_action.md` | Recommendations: justification and traceability. |
| `docs/business/E1_look_ahead_and_channels.md` | Forecast and payment channels: justification and traceability. |
| `docs/business/PRIORITY_SCORE_REQUEST.md` | Requirements of the priority score. |
| `docs/anomaly_types/README.md` | Catalog of every anomaly type; `names.txt` lists their names. |
| `docs/ui/SATIM_UI_BRIEF.md` | Design brief: SATIM identity and interface patterns. |

---

## 15. Glossary

| Term | Meaning |
|---|---|
| Merchant-day | One merchant on one day: the unit the engine scores (711 in the official test period). |
| Usual level | The merchant's normal activity for that weekday, from its previous 28 days (or similar merchants when its history is short). |
| Episode | Consecutive anomalous days of one merchant. |
| Incident | Anomalies grouped by a shared cause, for example one payment channel failing at several merchants on the same day. |
| Priority score | A score from 0 to 100 computed after detection to order the anomalies; it sets the criticality level. |
| Recovery status | Open, Recovering, Resolved or Still failing, read from the data after the anomaly. |
| Monitoring period | The dates of the loaded data: the only dates the platform shows. |
| Snapshot | A saved report; it never changes after it is generated. |
