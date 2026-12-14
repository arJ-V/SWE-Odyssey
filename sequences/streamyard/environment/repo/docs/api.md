# The read API

`sy-api` serves JSON on `SY_API_ADDR` (127.0.0.1:8300) to the dashboards and customer service (ADR
0010). Read-only. Times are RFC 3339 UTC; money is minor units with a currency; lists take
`?limit=` (default 100, at most 1000). Errors are `{"error": {"code": "...", "message": "..."}}`
with the HTTP status (`not_found` 404, `bad_request` 400, `internal` 500).

## Orders

`GET /v1/orders/{id}`

```json
{"order": {"order_id": "O-123456", "store_id": "901", "placed_at": "2025-06-02T10:00:00Z",
  "currency": "GBP", "gross_minor": 1250, "fulfilment": "OTHER", "delivery_speed": "STANDARD",
  "coupon_code": null, "customer_id": null, "status": "placed", "source": "avro",
  "device_type": "TILL", "device_id": "T901-01", "firmware": null,
  "lines": [{"line_no": 1, "sku": "SKU-10293", "qty": 1, "unit_price_minor": 1250, "line_total_minor": 1250}]}}
```

`status` is `placed` or `cancelled` (with `cancelled_at`). `source` is the path that landed it.

`GET /v1/orders/{id}/refunds`: `{"order_id", "refunds": [...], "refunded_minor"}`, each refund
`{refund_id, order_id, amount_minor, currency, reason_code, created_at, note, initiated_by}`.

`GET /v1/orders/{id}/payments`: `{"order_id", "payments": [...]}`, each payment `{payment_id,
order_id, amount_minor, currency, method, status, occurred_at, psp_reference, card_scheme,
three_ds}`.

## Stores

`GET /v1/stores`: `{"stores": [{id, name, city, country, timezone, currency}]}`.
`GET /v1/stores/{id}`: `{"store": {...}}`.
`GET /v1/stores/{id}/orders?from=&to=&limit=`: the store's orders placed in `[from, to)`, newest
first (default: the last day).
`GET /v1/stores/{id}/days?from=&to=`: `{"store_id", "days": [{day, orders, gross_minor,
currency}]}` from `store_daily_totals`, dates inclusive (`2006-01-02`).

## Other resources

`GET /v1/skus/{sku}/orders?limit=`: `{"sku", "order_ids": [...]}`, newest first.
`GET /v1/warehouses`: `{"warehouses": [{id, name, city, country, stock_code}]}`.
`GET /v1/dead-letters?group=&reason=&limit=`: `{"dead_letters": [{dlq_topic, dlq_partition,
dlq_offset, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at,
envelope}]}`, newest first.
`GET /v1/finance/exports?from=&to=`: `{"runs": [{run_id, day, run_at, order_count, refund_count,
orders_gross, refunds_total, daily_gross}]}`.
`GET /healthz`: `{"status": "ok"}` when the database answers.

## Paging and conditional requests

The resources below were added after the first release. They follow the conventions above and
add two of their own (`internal/api/pagination.go`, `internal/api/etag.go`).

**Cursors.** Lists take `?limit=` exactly as above (default 100, at most 1000) and also
`?cursor=`. A page carries `"limit"` and `"next_cursor"`: a string when more rows follow, `null`
on the last page. Pass the string back unchanged, with the same filters, to get the next page:

```
GET /v1/orders?store=207&from=2026-06-01&to=2026-06-08&limit=200
GET /v1/orders?store=207&from=2026-06-01&to=2026-06-08&limit=200&cursor=eyJsIjoib3JkZXJzIiwi...
```

Cursors are positions in the list's order (a time and a tie-breaking key), not offsets: rows that
land while you page never shift the pages you have not read yet, and rows that land behind your
position appear only when you start again. A cursor is tied to its list and its filters; using it
on another list, or with a filter added, removed or changed, is `400 bad_request`. `limit` may
change between pages. Cursors are opaque: do not build or edit them.

**Windows.** Lists over time take `?from=` and `?to=` (RFC 3339, or a date meaning midnight UTC)
as a half-open window `[from, to)`. Without either, the window is the list's default span ending
now; with only one, it extends from it by the default span. A window longer than the list's
maximum is `400`; page through shorter windows instead. Every page echoes the window it used as
`"from"` and `"to"`.

**Conditional GET.** Every `200` from these resources carries a weak `ETag` and a
`Cache-Control`; send the tag back in `If-None-Match` and an unchanged answer is
`304 Not Modified` with no body. The tag is of the answer, so the API still runs the query: a
304 saves the transfer and the client's parsing, not the database's work. `Cache-Control` is
`private, no-cache` for lists that move as sinks land rows, `private, max-age=60` for things that
rarely change once written (a refund, a dead letter, an export file's rows) and `no-store` for
`/readyz` and `/v1/status`. Errors are never cached. The first release's resources above carry no
`ETag`.

These resources answer `503` (`unavailable`, with `Retry-After: 5`) when the database is away for a
moment (a lost connection, too many clients, a timeout): ask again. A parameter Postgres cannot
hold answers `400` (`bad_request`).

## Readiness and status

`GET /readyz`: `200 {"status": "ready", "checks": [{name, ok, detail, ms}]}` when the database
answers within 2 s, the store directory is loaded and every table the API reads exists;
otherwise `503` with `{"error": {"code": "not_ready", "message": "not ready: <check> (<detail>)"}}`.
`/healthz` stays what `streamctl up` and the proxy wait on; `/readyz` is for a rehearsal or a
restore, where the database can answer before it holds what the API reads.

`GET /v1/status`: what this process is and what it reads:

```json
{"service": "sy-api", "build": {"go_version": "go1.26.10", "revision": "...", "vcs_time": "..."},
 "started_at": "2026-06-09T07:00:00Z", "uptime_s": 18000, "namespace": "",
 "database": {"server_version": "17.12", "migrations_applied": 29, "newest_migration": "0029_topic_owners.sql",
              "pool": {"max": 16, "total": 3, "idle": 3, "acquired": 0, "acquires": 912, "empty_acquires": 4}},
 "directory": {"stores": 12, "warehouses": 3}}
```

`namespace` is the sandbox namespace the process runs in (ADR 0006), empty outside a sandbox.
`newest_migration` is `null` on a database that `streamctl deploy --component migrate` never ran.

## Order search

`GET /v1/orders?store=&customer=&sku=&status=&fulfilment=&speed=&from=&to=&limit=&cursor=`:
order summaries, newest first by `placed_at`, paged.

```json
{"orders": [{"order_id": "O-40611", "store_id": "207", "placed_at": "2026-06-09T12:00:00Z",
   "currency": "EUR", "gross_minor": 2847, "fulfilment": "HOME_DELIVERY", "delivery_speed": "STANDARD",
   "status": "placed", "customer_id": "C-4410001", "line_count": 2}],
 "from": "2026-06-08T12:00:00Z", "to": "2026-06-09T12:00:00Z", "limit": 100, "next_cursor": null}
```

A summary has no lines (`GET /v1/orders/{id}` has them) and carries `cancelled_at` when
cancelled. Filters combine with AND:

| Parameter | Matches |
|---|---|
| `store` | the store's orders (`404` for a store the directory does not have) |
| `customer` | the customer's orders |
| `sku` | orders with a line of that SKU |
| `status` | `placed` or `cancelled` |
| `fulfilment` | a fulfilment channel code (like `HOME_DELIVERY`) |
| `speed` | the delivery speed |

The window is over `placed_at`: the last day by default and at most 31 days, or at most 400 days
when `customer` or `sku` is given (both narrow the search on their own index). Channel and speed
codes are upper case; a lower-case or malformed code is `400` rather than an empty list.

## Refunds

`GET /v1/refunds?from=&to=&order=&reason=&currency=&limit=&cursor=`: refunds newest first by
`created_at`, paged. The window is over `created_at` (the UTC instant finance's export books a
refund by, ADR 0011): the last 7 days by default, at most 92 days.

```json
{"refunds": [{"refund_id": "R-40611", "order_id": "O-40611", "amount_minor": 849, "currency": "EUR",
   "reason_code": "DAMAGED", "reason_description": "Item arrived damaged",
   "created_at": "2026-06-09T13:00:00Z", "note": "carrier confirmed", "initiated_by": null}],
 "from": "...", "to": "...", "limit": 100, "next_cursor": null}
```

`reason` is a reason code (`reason_codes`); `currency` an ISO code.

`GET /v1/refunds/{id}`: `{"refund": {...}, "order": {...summary...}}`. `order` is `null` when the
order has not landed (refunds and orders arrive on independent topics). `404` for an unknown id.

## Payments

`GET /v1/payments?from=&to=&status=&method=&currency=&order=&limit=&cursor=`: payments newest
first by `occurred_at`, each as in `/v1/orders/{id}/payments`, paged; the last day by default, at
most 31 days. `status` is one of `AUTHORISED`, `CAPTURED`, `DECLINED`, `VOIDED`; `method` one of
`CARD`, `WALLET`, `VOUCHER`, `CASH`, `OTHER` (the contract's symbols,
`schemas/payments.v1-value`); anything else is `400`. A payment row is the payment's latest status
by event time; the history of a payment is on the topic, not here.

`GET /v1/payments/{id}`: `{"payment": {...}, "order_payment_ids": [...]}`, the second being the
order's other payments (a retry after a decline, a split tender), oldest first.

`GET /v1/payments/summary?from=&to=&by=`: counts and amounts for a window (the last day by
default, at most 92 days), grouped by `status` (the default), `method`, `scheme` (card scheme;
`""` for payments without one) or `three_ds` (`yes`/`no`):

```json
{"by": "status", "from": "...", "to": "...", "count": 4, "groups": [
  {"value": "CAPTURED", "count": 3, "amount_minor": {"EUR": 4047, "GBP": 999}},
  {"value": "DECLINED", "count": 1, "amount_minor": {"EUR": 2847}}]}
```

Amounts are per currency and never added across currencies (ADR 0007).

## A day across stores

`GET /v1/days/{day}?country=&currency=`: every store's total for one store-local date from
`store_daily_totals`, as `/v1/stores/{id}/days` serves them one store at a time.

```json
{"day": "2026-06-09", "stores_listed": 3, "stores_reported": 2,
 "stores": [{"store_id": "207", "name": "...", "country": "DE", "timezone": "Europe/Berlin",
             "reported": true, "orders": 2, "gross_minor": 4047, "currency": "EUR"}, ...],
 "totals": {"EUR": {"orders": 2, "gross_minor": 4047}, "GBP": {"orders": 1, "gross_minor": 999}}}
```

`{day}` is a date (`2006-01-02`); each store's day is its own local date (ADR 0004), so one date
covers a different UTC span at stores in different zones. Every store the directory has open on
the date is listed (opened on or before it, not closed on or before it), with `"reported": false`
and zeros when `store_daily_totals` has no row for it; a store with a row is listed even if the
directory has since closed it. `country` (two letters, any case) and `currency` narrow the list
and the totals. Totals are per currency over the reported stores.

## Dead letters, counted and one at a time

`GET /v1/dead-letters/summary?group=&since=`: letters per consumer group and reason, from the
index sy-audit keeps (ADR 0003):

```json
{"count": 4, "groups": [{"group": "example-sink", "dlq_topic": "dlq.example-sink", "count": 3, "reasons": [
  {"reason": "invalid", "count": 1, "first_dead_at": "...", "last_dead_at": "...", "envelope_v1": 0, "envelope_v2": 1},
  {"reason": "undecodable", "count": 2, "first_dead_at": "...", "last_dead_at": "...", "envelope_v1": 0, "envelope_v2": 2}]}]}
```

`since` (a time or a date) counts only letters dead at or after it. The index holds what the
envelope's headers say; `streamctl dlq stats` counts the topics themselves, and `streamctl
inspect-dlq` shows the original bytes.

`GET /v1/dead-letters/{topic}/{partition}/{offset}`: one letter by its own position, as
`/v1/dead-letters` lists it (`dlq_topic`, `dlq_partition`, `dlq_offset`):

```json
{"dead_letter": {...as in /v1/dead-letters...}, "group": "example-sink", "same_origin": [...]}
```

`same_origin` lists the other letters filed from the same origin record (topic, partition,
offset), oldest first: a letter that was redriven (`streamctl dlq redrive`) and dead-lettered
again shows up here. `{topic}` is the logical name `dlq.<group>`; `404` for a position sy-audit
has not indexed.

## Finance export runs

`GET /v1/finance/exports/{run}`: one run of `GET /v1/finance/exports` with its file's state:

```json
{"run": {"run_id": 12, "day": "2026-06-09", "run_at": "...", "order_count": 3, "refund_count": 2,
         "orders_gross": {...}, "refunds_total": {...}, "daily_gross": {...}},
 "latest": true,
 "file": {"path": "2026-06-09/run-12.csv", "present": true, "agrees": true, "problems": []}}
```

`latest` says whether finance takes this run for its day (the newest run of the day, ADR 0011).
The file is looked for under the export directory (`SY_EXPORT_DIR`, or `var/exports` under the
repository sy-api runs from). `agrees` is whether the file still matches what the run recorded:
its checksum, its day, its orders and refunds counts and each section's totals per currency.
Each disagreement is a problem `{what, want, got}` (`want` from the run, `got` from the file),
for example `{"what": "orders total EUR", "want": "40.47", "got": "28.47"}`. The check compares
a file with its own run only; it does not recompute anything from the tables (re-run the export
for that) and does not compare one section with another.

`GET /v1/finance/exports/{run}/file?section=orders|refunds|daily&limit=&cursor=`: one section of
the run's file as JSON objects keyed by the file's own column names, in file order, paged:

```json
{"run_id": 12, "day": "2026-06-09", "section": "daily", "columns": ["store_id", "day", "currency", "orders", "gross_minor"],
 "total_rows": 2, "matches_run": true, "rows": [{"store_id": "207", ...}], "limit": 100, "next_cursor": null}
```

`section` defaults to `orders`. Values are strings, as in the file. `matches_run` is `false` when
the file on disk no longer has the run's checksum; the rows served are what the file holds now.
`404` when the run recorded no file or the file is not in the export directory.

The same checks are on the command line, without the API:

```
sy-finance-export --check --day 2026-06-09        the latest run of each day against its file (exit 1 if any disagrees)
sy-finance-export --check --from D --to D
sy-finance-export --check --run 12                one run
sy-finance-export --show 12 --format summary      a run's file: csv (as written), json, jsonl or summary
sy-finance-export --diff 11,12                    what changed between two runs' files, section by section
```

These modes only read: they write no file and no run row. `--dir` points them at another export
directory (finance's share, say). Without them `sy-finance-export` exports, as it always has.
