# ADR 0012: Staff reports read one snapshot on the replica

Status: accepted, August 2026

## Context

Until August 2026 the staff console had one report, `GET /reports/orders_by_region`. Finance, sales and the
warehouse each asked for more: sales by week, aged debt from the ledger, a region summary, stock cover, pick
performance, product sales and dormant customers. Each of these reads months or years of orders and lines.
Run on the primary, a two-year sales report competes with order entry at the busiest hour; run as a series
of separate queries, its totals and its detail rows can disagree when an order is submitted in between.

## Decision

- **One snapshot per report.** Every report reads through `Reports::Snapshot`
  (`app/services/reports/snapshot.rb`): the reading role (ADR 0004) and one `REPEATABLE READ` transaction, so
  every figure of a report is taken at the same moment. The report's `as_of` is the snapshot's time, in the
  JSON beside `seconds`, how long the report took.
- **One shape.** Reports inherit `Reports::Report` (`app/services/reports/report.rb`): parameters are parsed
  and bounded there (dates in ISO 8601, ranges of at most `MAX_DAYS`, two years, `region` one of the four),
  and `?format=csv` writes the report's main table, headers first, money in pounds with two decimals.
- **Computed from the ledger, not from caches.** The aged-debt report (`app/services/reports/aged_debt.rb`)
  buckets open invoices less their matched payments as of the snapshot. Credit control's own aged-debt view
  (`Credit::AgedDebt`, `GET /staff/aged_debt`, ADR 0008) shows the nightly balance figures and stays on the
  primary; the two can differ by the day's payments, and the report says which it is.
- **Reports are read-only.** No report writes, not even a "last run" stamp: a report that wrote could not
  run on the reading role.
- **Endpoints.** `GET /reports/sales_by_week`, `aged_debt`, `regions`, `stock_cover`, `pick_performance`,
  `product_sales` and `dormant_customers` (`app/controllers/api/v1/reports_controller.rb`), staff keys only.
  `docs/api-staff.md` lists their parameters.

## Consequences

- A report shows the data as of its snapshot, which lags the primary by the replica's apply delay. A sale
  submitted a second ago may be missing; the report's `as_of` says so.
- A long report holds its snapshot open on the replica for its whole run. The longest, sales by week over
  two years, takes well under a second on today's data; a report that grows past a few seconds is split by
  range rather than given a longer transaction.
- Adding a report is a subclass of `Reports::Report`, a route and a test in `test/services/reports/`.
