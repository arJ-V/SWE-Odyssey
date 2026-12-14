# Crateline partner API reference

For partners who place orders and fetch invoices with a customer key. It is the customer-key part of
`docs/api.md` in the main repository, with examples and, for each endpoint, the `crateline_client` call.
Where the two disagree, `docs/api.md` is right and this file is a bug.

## Contents

1. Keys and hosts
2. Requests and answers
3. Errors
4. Lists and pages
5. Customers
6. Products
7. Orders and lines
8. Invoices
9. Audit trail
10. Retrying safely
11. Changes to the API

## 1. Keys and hosts

Every request but `GET /api/v1/health` carries a key:

```
Authorization: Bearer ck_...
```

A customer key (`ck_...`) belongs to one customer and sees and changes that customer's records only. A
record of another customer answers 404, never 403, so a key cannot learn which ids exist. A new key works
at once. Ask your account manager for a key per system that calls us (your POS, your ERP), so that a
lost key is revoked without stopping the others.

The base URL is the one in your onboarding pack; every path below is under `/api/v1`.

```ruby
client = CratelineClient.new(ENV.fetch("CRATELINE_URL"), token: ENV.fetch("CRATELINE_TOKEN"))
client.health   # => {"status" => "ok", "schema_version" => "..."}
```

## 2. Requests and answers

Bodies are JSON (`Content-Type: application/json`), and so are answers. A success is an envelope:

```json
{"data": {"id": 41, "reference": "PO-41", "status": "draft"}}
```

Lists add `meta`:

```json
{"data": [{"id": 41}, {"id": 40}], "meta": {"page": 1, "per": 50}}
```

Times are ISO 8601 in UTC (`2026-10-05T09:12:00Z`), dates are `YYYY-MM-DD`, amounts are integer cents
(`4520` is 45.20). Ids are integers.

The gem answers models: `order.placed_at` is a `Time`, `invoice.due_on` a `Date`, `order.customer` a
`CratelineClient::CustomerRef`. `order.to_h` is the JSON object as it came.

## 3. Errors

```json
{"error": {"code": "validation_failed", "message": "Quantity must be greater than 0",
           "fields": {"quantity": ["must be greater than 0"]}}}
```

| Status | `code` | When | Gem class |
|---|---|---|---|
| 400 | `bad_request` | A parameter is malformed (a time that is not ISO 8601, an unknown subject table) | `BadRequest` |
| 401 | `unauthorized` | No key, or a key we do not know | `Unauthorized` |
| 403 | `forbidden` | A staff-only endpoint with a customer key | `Forbidden` |
| 404 | `not_found` | No such record, or another customer's | `NotFound` |
| 409 | `conflict` | The record is in a state that does not allow the change (an order that is not a draft) | `Conflict` |
| 422 | `validation_failed` | The values are not valid; `fields` says which | `ValidationFailed` |
| 422 | `feature_disabled` | The request uses a feature your account does not have | `FeatureDisabled` |
| 5xx | | Our fault; see section 10 | `ServerError` |

Every answer has an `X-Request-Id` header. Quote it when you write to us about a request; the gem keeps
it on errors as `error.request_id`.

```ruby
begin
  client.orders.add_line(order.id, product_id: 12, quantity: 0)
rescue CratelineClient::ValidationFailed => e
  e.fields  # => {"quantity" => ["must be greater than 0"]}
end
```

## 4. Lists and pages

Lists take `?page=` (from 1) and `?per=` (default 50, at most 200). There is no total: a page shorter
than `per` is the last. Lists are newest first, so a record created while you page can push an older one
onto the next page and you may see it twice; dedupe by id.

```ruby
page = client.orders.list(status: "submitted", page: 2, per: 100)   # one page
client.orders.each(status: "submitted") { |order| ... }             # all of them, 200 per request
client.invoices.each(overdue: true).first(10)                        # stops after the first page
```

## 5. Customers

`GET /customers` answers your own customer only (a one-element list); `GET /customers/:id` answers it
with what you owe.

| Field | Type | Notes |
|---|---|---|
| `id` | integer | |
| `account_code` | string | `ABC-0001`; on every invoice and statement |
| `name` | string | The name you trade under, as it appears on orders, invoices and statements |
| `legal_name` | string | The company we invoice |
| `email` | string | Where invoices are sent |
| `region` | string | `north`, `south`, `east`, `west` |
| `contact_name`, `contact_phone` | string | Who the depot calls about a delivery |
| `status` | string | `active`, `on_hold` (credit control has paused the account), `closed` |
| `credit_limit_cents` | integer | |
| `outstanding_cents` | integer | `GET /customers/:id` only: what you owe, as of our last balance refresh (nightly) |
| `created_at`, `updated_at` | time | |

`PATCH /customers/:id` changes `name`, `legal_name`, `email`, `region`, `contact_name` and
`contact_phone`:

```ruby
me = client.customers.me
client.customers.update(me.id, contact_name: "Night shift lead", contact_phone: "+44 113 496 0000")
```

## 6. Products

`GET /products` lists the active catalogue (`?q=` searches titles); `GET /products/:id` one product.

| Field | Type | Notes |
|---|---|---|
| `id` | integer | What a line names |
| `sku` | string | Our stock code (`SKU-<5 digits>`), as printed on the pack |
| `title` | string | |
| `unit` | string | What one quantity is: `25 kg sack`, `case of 24`, `20 l drum` |
| `price_cents` | integer | List price per unit; your order lines carry the price you pay |
| `active` | boolean | |

```ruby
catalogue = client.products.index_by_sku     # {"SKU-10012" => #<CratelineClient::Product ...>, ...}
```

The catalogue changes rarely; fetch it once a day, not per order.

## 7. Orders and lines

An order is a **draft** until you submit it. Only a draft's lines and reference change. Submitting
reserves stock and queues the invoice; after that the order moves through `submitted`, `picking` and
`shipped` on our side, or ends `cancelled`.

| Field | Type | Notes |
|---|---|---|
| `id` | integer | |
| `reference` | string | Yours: your PO number. Unique per customer is wise; we do not enforce it |
| `status` | string | `draft`, `submitted`, `picking`, `shipped`, `cancelled` |
| `placed_at` | time | When the draft was made |
| `submitted_at` | time | Null for a draft |
| `total_cents` | integer | The sum of the lines |
| `customer` | object | `{"id", "account_code", "name"}` |
| `updated_at` | time | Changes when a line changes |
| `lines` | array | `GET /orders/:id` only |

A line: `id`, `product_id`, `sku`, `title`, `quantity`, `unit_price_cents`, `line_total_cents`.

| Request | Body | Gem |
|---|---|---|
| `GET /orders` | `?status=`, `?reference=`, `?placed_after=`, `?placed_before=` | `orders.list`, `orders.each`, `orders.find_by_reference` |
| `GET /orders/:id` | | `orders.find(id)` |
| `POST /orders` | `{"order": {"reference"}}` | `orders.create(reference:)` |
| `PATCH /orders/:id` | `{"order": {"reference"}}` (not once invoiced) | `orders.update(id, reference:)` |
| `POST /orders/:id/lines` | `{"line": {"product_id", "quantity"}}` | `orders.add_line(id, product_id:, quantity:)` |
| `PATCH /orders/:id/lines/:line_id` | `{"line": {"quantity"}}` | `orders.update_line(id, line_id, quantity:)` |
| `DELETE /orders/:id/lines/:line_id` | | `orders.remove_line(id, line_id)` |
| `POST /orders/:id/submit` | | `orders.submit(id)` |
| `POST /orders/bulk_cancel` | `{"ids": [...]}`; needs the `bulk_cancel` feature | `orders.bulk_cancel(ids)` |

Submitting a draft with no lines, or with a product we are short of, answers 422 and the order stays a
draft; change the lines and submit again. `bulk_cancel` cancels the drafts and not yet invoiced orders
among the ids and answers the ids it cancelled; the others are left as they are.

The whole flow, with the gem:

```ruby
order = client.orders.place(reference: "PO-1001", lines: [{ product_id: 12, quantity: 4 }], submit: true)
```

If a line fails, `place` raises with the draft's id on the error (`e.order_id`): fix the line and call
`orders.submit`, or cancel the draft with `orders.bulk_cancel([e.order_id])`.

## 8. Invoices

One invoice per submitted order, issued when the order is submitted, numbered `INV-<year>-<6 digits>`
without gaps. An issued invoice never changes; a correction is a new invoice.

| Field | Type | Notes |
|---|---|---|
| `id` | integer | |
| `number` | string | |
| `status` | string | `issued`, `paid`, `void` |
| `issued_at` | time | |
| `due_on` | date | Your terms from `issued_at` |
| `total_cents` | integer | |
| `order_id`, `order_reference` | | The order it bills |
| `customer` | object | `{"id", "account_code", "name"}` |
| `downloaded_at` | time | The first time anyone downloaded the PDF |

| Request | Gem |
|---|---|
| `GET /invoices` (`?status=`, `?overdue=true`, `?issued_after=`, `?issued_before=`) | `invoices.list`, `invoices.each` |
| `GET /invoices/:id` | `invoices.find(id)` |
| `GET /invoices/:id/pdf` (`application/pdf`) | `invoices.pdf(id)`, `invoices.save_pdf(id, file)` |

Overdue means issued and past `due_on`. Payments are matched to invoices by our bank import each
morning, so an invoice you paid yesterday can still read `issued` until then.

## 9. Audit trail

`GET /audit_events?subject_table=orders&subject_id=41` lists the changes to one of your orders, invoices
or your customer record, oldest first: `action` (`insert`, `update`, `delete`), `changed` (the columns and
their new values), `actor` and `occurred_at`. Your own changes show your key as the actor (`key:<id>`).

```ruby
client.audit_events.for_order(41).each { |e| puts "#{e.occurred_at} #{e.action} #{e.changed_columns.join(', ')}" }
```

## 10. Retrying safely

A request that could not connect was not seen by us: send it again. A 502, 503 or 504 comes from our
load balancer while a release or a restart is under way, and the request may or may not have reached the
application. The gem sends every such request again (up to three times, then raises), which is what
1.x did:

- `GET`, `PATCH` of a reference, `PATCH` of a line's quantity, `DELETE` of a line, `submit` and
  `bulk_cancel` are safe to repeat: the second does what the first did or answers 409.
- `POST /orders` and `POST /orders/:id/lines` are not. If you create orders unattended, look the order up
  by your reference before creating it again (`orders.find_by_reference`), and check a draft's lines
  before adding one again.

Keep your client's timeout above our slowest answer you use (15 s is enough for every customer
endpoint).

## 11. Changes to the API

We add fields and endpoints without notice; we never remove or rename one without a period in which
both work, announced to your technical contact. Read fields you need by name and ignore the rest (the
gem does). A gem release follows each addition; until then the field is in `record["field"]`.
