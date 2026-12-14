# Crateline API v1: staff console, reports and partner events

The staff and partner parts of the API. Authentication, the envelope, errors and pagination are as in
`docs/api.md`.

## Staff console

Every path below is under `/api/v1/staff` and needs a staff key (403 otherwise). ADR 0011; the services are in
`app/services/staff_console/`, `app/services/credit/` and `app/services/warehouse/`.

### Customers and keys

| Method and path | Notes |
|---|---|
| `GET /staff/customers` | `?q=` (an account code exactly, or the start of the name), `region`, `status`, `partner`, `on_hold` |
| `GET /staff/customers/:id` | The customer, its balance as last refreshed, open hold, keys and flags |
| `GET /staff/customers/:id/activity` | `?days=90&kind=`: account changes, orders, keys, holds, letters, newest first |
| `POST /staff/customers` | `{"customer": {...}}`; `account_code` is made from the name when not given |
| `PATCH /staff/customers/:id` | `{"customer": {...}}`; status changes go through close and reopen |
| `POST /staff/customers/:id/close` | `{"reason"}`. 409 while the customer owes money or has open orders; revokes its keys, pauses its partner endpoint |
| `POST /staff/customers/:id/reopen` | Active again; keys are issued afresh |
| `GET /staff/customers/:id/keys`, `GET /staff/keys?kind=staff` | Keys without tokens |
| `POST /staff/customers/:id/keys`, `POST /staff/keys` | `{"key": {"label", "note"}}` (`"kind": "staff"` for a staff key). The token is in this response only |
| `GET /staff/keys/:id` | The key and its log |
| `POST /staff/keys/:id/rotate` | `{"note"}`. The old token stops at once; the new one is in this response only |
| `DELETE /staff/keys/:id` | `{"note"}`. Revokes |
| `GET /staff/keys/events` | `?customer_id=&api_key_id=`: the key log |

### Credit control

| Method and path | Notes |
|---|---|
| `GET /staff/customers/:id/credit_limit`, `PUT ...` | `{"credit_limit_cents"}` |
| `GET /staff/customers/:id/credit_limit/history` | Every change, newest first, from the audit trail |
| `POST /staff/credit_limits/apply` | `{"customer_ids": [...]}`: applies the quarterly review's suggestions |
| `GET /staff/holds` | `?state=current\|lifted&reason=&customer_id=` |
| `GET /staff/holds/review` | Open holds due for review, and customers to consider holding |
| `POST /staff/customers/:id/holds` | `{"hold": {"reason", "note", "review_on"}}`; a customer has at most one open hold |
| `PATCH /staff/holds/:id` | `{"hold": {"note", "review_on"}}` |
| `POST /staff/holds/:id/release` | `{"note"}` |
| `GET /staff/dunning` | `?customer_id=&stage=&since=`: letters sent |
| `GET /staff/dunning/:id`, `GET /staff/dunning/:id/pdf` | One letter; the PDF as it prints today |
| `GET /staff/dunning/preview` | `?on=`: what a run on that day would send |
| `GET /staff/dunning/statement/:customer_id` | The live statement of account; `?format=pdf` |
| `GET /staff/aged_debt` | `?region=&min_overdue_cents=`: from the nightly balances, worst first |
| `GET /staff/payments` | `?unmatched=true&customer_id=&since=` |
| `GET /staff/payments/suggestions` | `?invoice_number=`: unmatched payments of the invoice's customer that could pay it |
| `POST /staff/payments/:id/allocate` | `{"invoice_number"}` |

### The order desk

| Method and path | Notes |
|---|---|
| `GET /staff/orders` | `?status=&region=&customer_id=&placed_after=&placed_before=&min_total_cents=&q=` |
| `GET /staff/orders/export` | The same filters, as CSV |
| `GET /staff/orders/:id` | With lines and the order's history |
| `POST /staff/orders` | A phone order: `{"order": {"customer_id", "reference", "lines": [{"sku", "quantity"}], "submit": true}}` |
| `POST /staff/orders/:id/cancel` | `{"reason"}`: as the customer's own bulk cancel would |

### Warehouse

| Method and path | Notes |
|---|---|
| `GET /staff/waves` | `?status=open\|<status>&region=&pick_on=` |
| `GET /staff/waves/:id` | The wave and its lines |
| `POST /staff/waves` | `{"wave": {"region", "pick_on", "cutoff_at", "max_cases"}}`: plans the region's waves |
| `GET /staff/waves/:id/sheet` | The wave sheet; `?format=text` for the printable text |
| `POST /staff/waves/:id/release`, `/picks`, `/dispatch`, `/cancel` | `picks`: `{"picks": [{"line_id", "picked", "short_reason"}]}` |
| `GET /staff/stock` | `?below_reorder=true&aisle=A07` |
| `GET /staff/stock/:product_id` | `?kind=&from=&to=`: figures and movements, newest first |
| `POST /staff/stock/:product_id/receipts`, `/returns`, `/write_offs` | `{"cases", ...}` with a delivery note, reference or reason |
| `PUT /staff/stock/:product_id/on_hand` | `{"on_hand", "reason"}`: a supervisor's correction |
| `PUT /staff/stock/:product_id/bin` | `{"bin", "pick_sequence", "reorder_level", "reorder_cases"}` |
| `GET /staff/stock/replenishment`, `GET /staff/stock/count_sheet` | `count_sheet?aisle=`: CSV |
| `GET /staff/stock/files`, `GET /staff/stock/files/:id`, `POST /staff/stock/files` | Stock count files; `"check": true` reports without applying |

### Partner endpoints and events

| Method and path | Notes |
|---|---|
| `GET /staff/partner_endpoints` | `?failing=true&active=` |
| `GET /staff/partner_endpoints/stats` | `?days=7`: attempts, success rate, latency per endpoint |
| `GET /staff/partner_endpoints/:id` | The endpoint; the secret's last four characters only |
| `POST /staff/customers/:id/partner_endpoint` | `{"endpoint": {"url", "event_types": [...]}}`; the secret is in this response only |
| `PATCH /staff/partner_endpoints/:id`, `DELETE ...` | Deleting gives up the endpoint's pending events |
| `POST /staff/partner_endpoints/:id/rotate_secret` | The new secret, once; used at once |
| `POST /staff/partner_endpoints/:id/pause`, `/resume` | `pause`: `{"reason"}` |
| `POST /staff/partner_endpoints/:id/ping` | A signed test event, sent now |
| `POST /staff/partner_endpoints/:id/backfill` | `{"since"}`: the customer's orders' current state as events |
| `POST /staff/partner_endpoints/:id/redeliver` | `{"from", "to", "delivered": true}` |
| `GET /staff/order_events` | `?state=&partner_endpoint_id=&customer_id=&order_id=&since=` |
| `GET /staff/order_events/:id`, `POST /staff/order_events/:id/redeliver` | |

## Staff reports

Staff keys. Each reads one `REPEATABLE READ` snapshot on the replica (ADR 0012) and answers `as_of` (when the
snapshot was taken) and `seconds`; `?format=csv` gives the report's main table. Ranges are at most two years.
Parameters: runbook `staff-reports.md`.

`GET /reports/sales_by_week`, `/reports/aged_debt`, `/reports/regions`, `/reports/stock_cover`,
`/reports/pick_performance`, `/reports/product_sales`, `/reports/dormant_customers`.

## Partner events

Order events for a customer's point-of-sale system (ADR 0010). Two ways to receive them:

- **Push.** Staff register an endpoint for the customer. Each event is POSTed as JSON with
  `X-Crateline-Signature: t=<unix seconds>,v1=<hex HMAC-SHA256 of "<t>.<body>">`, keyed with the endpoint's
  secret. Refuse a request whose `t` is more than five minutes old.
- **Pull.** `GET /partner_events?after=<event id>&limit=100&type=` with the customer's key: the customer's events
  after that one, oldest first, as the feed would have delivered them.

Event types: `order.created`, `order.submitted`, `order.picking`, `order.shipped`, `order.cancelled`,
`order.updated`. Each event has an `id`, a `type`, `created_at` and the payload's `version`; the `order` in it is
the payload contract of that version, not the API's order.

The receiver's half of the contract (also in `tools/partner-mock/README.md`):

- An event may arrive more than once. **Deduplicate on `id`.**
- Answer 2xx as soon as the event is stored and do the work afterwards; the feed waits at most 10 seconds,
  and anything else is a failure, retried with backoff for several hours.
- Events of one endpoint arrive in order. Answer `410 Gone` to stop deliveries; the endpoint stays paused
  until staff resume it.
