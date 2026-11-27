# Real-time analysis (FR-16)

The platform reads new transactions from the bank's database at a period the administrator chooses. It cleans them
and adds them to the data already loaded; nothing already shown is removed. It then scores them, and only the
screens whose data changed are updated.

## Live On / Off and testing a file alone (FR-17)
- **Switch:** admins see an On / Off switch on the *Live* badge in the top bar and in *Parameters → Live status*.
  Analysts only see the state. Every switch is written to the audit trail (`live_switched_on` / `live_switched_off`).
- **Off:** the bank is no longer read and the screen stays exactly as it is.
- **Loading a file while live is off:** uploading or activating a file runs the workflow on **that file alone**:
  - no bank rows and no other file are mixed in;
  - the history is still used as the merchants' reference, as for any upload.
- **Loading a file while live is on:** live switches off automatically so the file is still tested alone. The Load data
  page says so.
- **On:** the platform returns to the **live view**:
  - the data the feed runs on (`live_source.base_dataset_id`) is activated again, if a file was tested in the meantime;
  - it is re-analysed with every bank row read so far;
  - the feed then catches up with the rows added while it was off;
  - the tested file stays in the Datasets list.
- **Rule** (`live.live_view`): live rows are part of an analysis only when the feed is on **and** the data on screen is
  its base. `live_state.shown` records whether they are on screen now. When they are already shown, switching back on
  needs no re-run.

## Using it
1. **Parameters** (admin) → *Bank database*:
   - choose the type (SQLite file, PostgreSQL, MySQL / MariaDB), the table and the *read position column*: a column
     that grows with every new row, such as an auto-increment `id` or the insertion time;
   - the table needs the 7 columns of the official files: `merchant_id, masked_pan, transaction_date, amount,
     payment_channel, transaction_status, merchant_category`.
2. **Test connection**: shows the row count and date range, or exactly what is wrong (file not found, table not found,
   missing columns, driver not installed, login refused).
3. **Automatic refresh**: switch it on and pick the period (10 s to 1 h). Click **Save**.
4. **Live status** shows the last check, the next check, the transactions read, the rows removed by cleaning, the
   latest transaction and the day in progress. Buttons:
   - *Fetch now*;
   - *Analyse the day in progress now*;
   - *Remove fetched data*: takes the live rows off the platform and switches the feed off. The loaded file is kept.
5. **Recent refreshes** lists every refresh that brought data, closed a day or failed: rows added, rows removed by
   cleaning, days re-analysed, new anomalies, duration.

**Demo** (simulated bank database):

```bash
python platform/test_data/generate_live_demo.py                                    # creates live_demo.xlsx (already in the repo)
python platform/tools/live_feed.py --db platform/backend/var/bank.db --source platform/test_data/live_demo.xlsx --step 1D --every 30
```

Then in **Parameters**, set *SQLite file* = `var/bank.db`, table `transactions`, column `id`, automatic refresh on.

`live_demo.xlsx` covers the 14 days right after the official test file (14–27 Nov 2026) for the same 36 merchants.
It has planted scenarios, with the answers in `live_demo_expected.xlsx`:

| Date | Scenario |
|---|---|
| 18–19 Nov | Interruption, MER-7175 |
| 21 Nov | Declines, MER-5446 |
| 23 Nov | E-commerce outage, 15 merchants |
| 25 Nov | Surge, MER-8657 |
| 26 Nov | Partial outage, MER-2729 |

Result when replayed day by day: **17 of 20 expected anomalies caught, 0 false alarms**. The e-commerce outage is
grouped as one incident of 13 merchants. The partial outage is missed, which is the model's known weak spot.

## What one refresh does (`backend/app/live.py: refresh`)
1. **Read** the rows after the saved read position, read-only (SQLite is opened with `mode=ro`), at most 200,000 rows
   per refresh, in batches of 20,000. A batch never splits a group of rows that share the same cursor value.
2. **Clean** them with the AI engine's own `clean()`:
   - rows whose merchant id is not `MER-…` are removed;
   - an accepted or refunded payment with an amount ≤ 0 is removed;
   - unreadable dates and duplicates are removed;
   - the same payment read twice (from the file and the feed) is kept once;
   - a missing category is taken from the merchant's other rows.
3. **Score**: the model runs on the loaded file plus every live row. It needs the earlier days for its 28-day reference.
   This takes about 5 s for 20 days and grows with the data (about 15 s for 34 days on this laptop).
4. **Store only the difference** (`pipeline.apply_changes`):
   - new transactions are **appended**;
   - merchant-days, episodes and merchants are compared value by value with what is stored, and only the changed rows
     are updated;
   - rows already shown keep their ids, so links stay valid.
5. **Log the change**: increase the data version and record what changed, so each browser re-fetches only what it
   needs. A change records its *topics* (`tx`, `scores`, `meta`), *dates*, *merchants* and *categories*.

The read position, the stored rows and the change log are committed in **one transaction**. A failed refresh
(database down, model error) changes nothing; the same rows are read again next time. Each row is added **exactly
once**; `test_failed_refresh_changes_nothing` checks this.

### The day in progress
Half a day would look like a drop in activity, so the last live day is **shown but not scored** until it is complete.
It counts as complete when any of these happens:
- transactions of a later day arrive;
- for a real-time feed whose dates are around today, the clock passes midnight + 30 min;
- an administrator clicks *Analyse the day in progress now*.

Rows that arrive late for a closed day are still added, and that day is re-analysed. (`pipeline.open_day_for`)

### Stable episode ids
The engine numbers episodes with one counter across all merchants, so one new episode used to rename every later
merchant's episodes. The platform renumbers them per merchant in date order (`pipeline.stable_episode_ids`). Adding
days never renames an existing episode. The engine is unchanged; the same fix there would be a one-line change in
`statistical.finalize`.

## Updating only the screens concerned (`frontend/src/live.ts`)
**What the browser downloads:**
- It polls `GET /api/live/status`, a few hundred bytes, every *period ÷ 2* (between 3 and 15 s; every 30 s when the
  feed is off).
- When the JSON is identical, nothing happens and nothing re-renders.

**How each component reacts:**
- Each data component declares its scope: `useApi(path, { topics, start, end, merchant, category })`.
- `useLiveVersion(scope)` returns the version of the last change that concerns that scope. It is a number, read
  through `useSyncExternalStore`, so a component re-renders only when **its** number moves.
- The component then re-fetches quietly: no spinner, and no re-render if the answer is identical.

**Examples:**
- A new transaction for MER-7175 on 18 Nov re-fetches the Overview, the Transactions list and MER-7175's page.
- That same change leaves MER-1000's page, an Overview filtered to a category not concerned, or a period ending before
  18 Nov untouched.
- Pages that are not on screen are not mounted, so they are not touched. They load fresh data when opened.
- Saved reports are snapshots and never refresh.
- The filter bar reloads its options only on a `meta` change (new dates, merchants, categories or channels).
- The *day in progress* note and the live indicator are separate small components.
- The whole page is rebuilt only after a full run (new dataset loaded), as before.

| Component | Re-fetched when a change concerns |
|---|---|
| Overview, Merchants | `tx` or `scores`, its period and category |
| Transactions | `tx`, its period, category and merchant |
| Anomalies, Incidents (Reports page), incident detail | `scores`, its period and category |
| Merchant detail | `tx` or `scores` for that merchant |
| Anomaly detail | `scores` for that episode's merchant |
| Filter bar | `meta` |
| Saved reports, Load data, Administration | never (not live data) |

## Security and privacy
- **Admin only:** every setting and action requires the admin role; analysts can only read the status. Every change is
  written to the audit trail (`live_source_updated`, `live_day_closed`, `live_data_removed`).
- **Read-only access:** SQLite is opened read-only, and the platform refuses its own database. For PostgreSQL / MySQL,
  use an account that can only `SELECT` the table.
- **The password** is encrypted at rest (HMAC-SHA256 key stream + authentication tag, key derived from `SECRET_KEY`,
  standard library only). It is never returned by the API and is removed from error messages.
- **No card data in the platform database (NFR-02):**
  - card numbers become tokens in memory only;
  - live rows are kept in server memory and re-read from the bank's database after a restart (rows up to the saved
    read position);
  - `test_no_card_data_reaches_the_platform_database` scans the database file.
- **No SQL injection:** table and column names are checked against a strict pattern and quoted by SQLAlchemy.
  Values are bound parameters.

## Limits and next steps
- **Refresh time grows with the data:** each refresh re-scores everything, about 5–15 s here.
  - `amount_shift` in `ai_engine/data/daily_features.py` takes ~55% of that time; it is a Python loop over every
    merchant and day.
  - Vectorising it, or scoring only the last 28 + N days, would make refreshes ~2–3× faster. Both are engine changes.
- **The source table must be append-only:** rows changed or deleted after they were read are not re-read. A bank
  feed (staging table or change log) works this way.
- **One server process:** the worker is a thread. With several processes, a database lock (lease) must choose a single
  worker.
- **Partial days are not scored:** the intraday "expected by now" check from the earlier real-time plan is not built.
- **Drivers:** PostgreSQL and MySQL need their Python driver on the server (`psycopg2-binary` / `pymysql`). They are
  not installed by default; SQLite works out of the box.
- **If the bank database is unreachable when a full run is needed** (new dataset loaded), the run fails and the
  previous data stays shown. Use *Remove fetched data* to detach the feed.
