# Runbook: month-end close

Finance closes a month a few working days after it ends (ADR 0005).

## What finance does

1. Takes the month's numbers from the finance close pack (`mart_finance__revenue_monthly`) on the
   close date, including the adjustments booked into the month.
2. Signs them: `net_revenue/month=YYYY-MM/signed.parquet` under the close root, per account.
3. Adds the month to `calendar.csv` with the close date.

## What the warehouse does

From the next build on, the month is served from the signed file. Anything that changes in it later
(a late invoice, a correction) is booked as a `prior_period_adjustment` in the first open month, per
account. `dh_close_reconciles` checks that at every build; a failure reads

```
FAIL H5-close mart_finance__revenue_monthly RB-000231: closed months computed 1180.00, signed 1240.00, adjustment booked 0.00
```

and means the adjustments do not account for the difference between what the closed months compute
to today and what was signed.

## Checking a close

```
bin/dh sql "select month, line_source, sum(net_revenue_usd) from marts.mart_finance__revenue_monthly group by all order by all"
bin/dh sql --drops "select * from read_csv('calendar.csv')"
```
