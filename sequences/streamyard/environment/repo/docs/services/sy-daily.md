# sy-daily

Keeps `store_daily_totals`: for each store and store-local day, the number of orders and their
gross value in the store's currency. The store dashboards' day view, `GET /v1/stores/{id}/days`,
`GET /v1/days/{day}` and the `daily` section of finance's export read it; finance compares it with
the stores' till reports (docs/integrations/finance.md).

| | |
|---|---|
| Group | `store-daily` |
| Reads | the topics of its entry in `deploy/services.yaml` |
| Writes | `store_daily_totals` |
| Dead letters | as its entry says (`dlq: true` and `deploy/dlq.yaml`) |
| Code | `cmd/sy-daily/main.go`, `internal/daily/` |

## The day of an order

An order counts on its store-local day as ADR 0004 defines it, computed by `pkg/eventtime` with
the store's zone from the directory (`pkg/stores`, ADR 0012). A store-local day is 23, 24 or 25
hours long; nothing here may assume 24 (docs/postmortems/2026-04-01-finance-file-dst.md).

## How it differs from the other consumers

`internal/daily`'s sink writes totals rather than one row per record. Where it has an exemption
from a gate rule, `tools/gate/allowlist.yaml` lists it with the reason.

A record the sink cannot count (a store the directory does not know, an order that fails
`orders.Validate`) is logged as `not counted`, with its position and why, and adds nothing.

## Operating it

- Position: `bin/streamctl lag store-daily`, `bin/streamctl groups report store-daily`.
- `bin/streamctl status` shows it as paused when a ledger step paused it (`service.pause`, ADR
  0005); it then stays stopped through `up` until a `service.resume` step.
- A store's totals: `GET /v1/stores/{id}/days?from=&to=`; one date across stores:
  `GET /v1/days/{day}`.
