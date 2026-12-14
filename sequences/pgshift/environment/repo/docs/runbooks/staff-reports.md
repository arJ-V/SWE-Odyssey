# Runbook: staff reports

Staff reports (ADR 0012) read one `REPEATABLE READ` snapshot on the replica. Each answers JSON, or CSV with
`?format=csv`, and says when its snapshot was taken (`as_of`) and how long it took (`seconds`).

| Report | Path | Parameters |
|---|---|---|
| Orders by region | `GET /reports/orders_by_region` | `since` (default 90 days ago) |
| Sales by week | `GET /reports/sales_by_week` | `from`, `to` (default the last 12 weeks), `region`, `product_id` |
| Aged debt | `GET /reports/aged_debt` | `on`, `region`, `min_cents` |
| Regions | `GET /reports/regions` | `from`, `to` (default four weeks), compared with the period before |
| Stock cover | `GET /reports/stock_cover` | `weeks` of sales to average (default 4), `on` |
| Pick performance | `GET /reports/pick_performance` | `from`, `to` (default two weeks), `region` |
| Product sales | `GET /reports/product_sales` | `from`, `to`, `region`, `min_cases` |
| Dormant customers | `GET /reports/dormant_customers` | `weeks` without an order (default 6), `on`, `region` |

Ranges are at most two years (`Reports::Report::MAX_DAYS`). Dates are ISO 8601.

## "The report is missing today's orders"

A report reads the replica, which applies the primary's changes with a short delay; `as_of` says when the
snapshot was taken. An order submitted seconds ago may not be in it yet. Run it again a minute later.

## "The report's aged debt differs from credit control's"

`GET /reports/aged_debt` is computed from invoices and payments at the snapshot; credit control's
`GET /staff/aged_debt` shows the nightly balances (runbook `credit-holds.md`). They differ by the day's
payments and invoices.

## A report is slow

Every report should answer in a few seconds. If one does not, run it for a shorter range and tell engineering
which report and parameters; do not run it in a loop. Reports hold their snapshot for their whole run.
