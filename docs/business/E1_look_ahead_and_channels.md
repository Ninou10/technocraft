# E1 Look ahead and the payment channels radar: business justification

Two extensions that help SATIM **anticipate** (spec §3.4, E1) and decide **which channel to focus on**. Both run inside
the platform on the backend's own computations, show only the loaded data, and never use the word "fraud".

## 1. Look ahead: the next 7 days

**Question it answers:** *what activity should we expect next week, network-wide, per category and per merchant, and
which days need preparation?*

**Who uses it, for what:**
| User | Decision |
|---|---|
| SATIM network operations | staff and watch the switch on busy days; expect quiet days (holidays) instead of raising alarms |
| Analyst | read a merchant's expected range: a day far below it is worth a look even before the day is over |
| Management | a calibrated baseline of next week's payments and accepted value |

**How far to trust it** (measured, shown on the page):
- **Backtest:** from 46 past dates, the next 7 days were forecast with past data only, against two methods anyone would
  try first.
- **Error, payments:** network **4.9%** (same weekday last week 7.4%, last 7 days average 8.0%), per merchant
  **23.3%** (34.7% / 27.3%).
- **Ranges:** the 80% range held the real value **76%** of the time per merchant and **88%** network-wide, on dates
  not used to set it.
- **Honest limits:** 74 days of data; the holiday effect rests on one holiday (1 Nov, x0.60); it forecasts normal
  activity and cannot foresee an outage (that is the detection's job).

**Traceability:** page `/forecast` (menu Monitor > Look ahead), endpoint `GET /api/forecast`, logic
`platform/backend/app/forecast.py` (`LEVEL_DAYS`, `FACTOR_DAYS`, `SHRINK`, `COVERAGE`, `ASSUMED_HOLIDAY`,
`NOTABLE_DAY`), tests `platform/backend/tests/test_forecast.py`, decision D-52.

## 2. Payment channels radar: which channel to focus on

**Question it answers:** *over the last 14 days, which payment channel carries the value, which grows or declines, which
refuses the most, and did one channel move against the others?*

**What the official data says** (last 14 days, all merchants):
- **POS terminal carries the most value:** 33% of accepted payments.
- **Mobile app is growing fastest:** +8% payments week on week; bank transfer is declining (-7%).
- **E-commerce has the lowest acceptance:** 91% of its payments accepted vs 93% network-wide.
- **On the alert ring:** e-commerce on 5 Nov (network incident INC-2026-11-05-ECOM): 23% of the day's accepted payments
  vs 34% usually.
- **Not flagged on purpose:** the 1 Nov public holiday, where every channel dropped together.

**Why it is built this way:**
- **Accepted payments, not attempts:** during the outage customers kept trying e-commerce; only the accepted share shows
  the loss.
- **One readable scale:** the engine's alert level sits exactly on the 0.9 ring and the edge is never reached, so
  "on the ring" means the same thing as an alert elsewhere in the platform.
- **Privacy:** categories with fewer than 3 merchants are merged into "Other".

**Traceability:** page `/channels` (menu Monitor > Payment channels), endpoint `GET /api/channels/radar?days=14&category=`,
logic `platform/backend/app/channels.py` (`ALERT`, `MIN_DAY_TOTAL`, `MIN_MERCHANTS`), tests
`platform/backend/tests/test_channels.py`, decision D-53.
