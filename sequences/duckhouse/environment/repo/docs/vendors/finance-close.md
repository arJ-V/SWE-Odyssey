# Finance's close

Finance closes each month a few days after it ends and drops what it signed under the close root
(`DH_CLOSE_ROOT`, default `/srv/finance-close`). ADR 0005 says how the warehouse uses it.

| File | Columns | What |
|---|---|---|
| `calendar.csv` | `month`, `closed_on` | one row per closed month: its first day and the day it closed |
| `net_revenue/month=YYYY-MM/signed.parquet` | `month`, `account_id`, `net_revenue_usd` | the month's net revenue per account, as signed, including `UNMAPPED` |
| `reference/plan_codes.csv` | `plan_code`, `finance_code`, `valid_from`, `valid_to` | finance's code for each of our plans, with the dates each code applies (an empty `valid_to`: still in force) |

The signed net revenue of a month is what the warehouse reported for it at the close: the month's
revenue plus the adjustments booked into it.

Finance never changes a signed file. When it signs a month again (after correcting its own numbers),
it adds `signed-<n>.parquet` beside the first file of that month (`n` from 2): each signature is the
whole month, and the one with the highest `n` is what finance stands by.
