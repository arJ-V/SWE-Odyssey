# Development fixtures

Sample records for a sandbox (ADR 0006), to try a consumer change end to end without waiting
for the copied topics to hold the case you need. They belong to store 901 and warehouse DEV1,
which `bin/streamctl dev seed` adds to a sandbox's database (`db/seed/dev.sql`). Every id starts
with `DEV-`, like the seed's own orders: `DEV-O-400xx` for orders, `DEV-P-400xx` for payments,
`DEV-R-400xx` for refunds, so a fixture never lands on top of a row the sandbox copied. Nothing
here may be produced to the deployed environment: `streamctl produce` refuses to write without a
namespace.

## Layout

One directory per topic (`topics/topics.yaml`), one file per case:

```
dev/fixtures/<topic>/v<N>-<case>.jsonl
```

`N` is the version of the topic's value subject the records are written with: what
`--schema-version` takes. Each line is one record as JSON, in the shape `streamctl produce` reads
(field names of the Avro schema; times as RFC 3339; a union field as its plain value or absent for
its default). The record key is the topic's `key` field of each value.

| File | Records | What a correct sink does with them |
|---|---|---|
| `orders.v2/v4-placed.jsonl` | 8 orders: every fulfilment channel, every device type, an express delivery, a coupon, a line discount (DEV-O-40006) and a free order (DEV-O-40008) | lands all 8 in `orders` and `order_lines` |
| `orders.v2/v4-invalid.jsonl` | 5 orders that decode but break one rule each of `orders.Validate`: an unknown store, the wrong currency, no lines, a total that is not the sum of its lines, a zero quantity | lands none; 5 letters, reason `invalid`, on `dlq.orders-sink` |
| `orders.v2/v2-older-writer.jsonl` | 2 orders written with v2 (before `delivery_speed` and `source`) | lands both, `delivery_speed` `STANDARD`, no device |
| `payments.v1/v4-lifecycle.jsonl` | 10 events of 7 payments: authorise then capture, a capture that arrives before its authorisation (DEV-P-40003), a decline and a second payment of the same order (DEV-O-40004), a void (DEV-P-40006) | one row per payment id with its latest status by event time: DEV-P-40003 `CAPTURED`, DEV-P-40006 `VOIDED` |
| `payments.v1/v4-invalid.jsonl` | 3 payments that fail `payments.Validate`: a zero amount, a currency the database does not know, no order id | 3 letters, reason `invalid`, on `dlq.payments-sink` |
| `payments.v1/v1-older-writer.jsonl` | 2 payments written with v1 (before the provider fields) | lands both, `three_ds` false |
| `refunds.v1/v3-refunds.jsonl` | 4 refunds of placed orders, two of one order (DEV-O-40007), with notes and an initiator | lands each refund once |

## Using them

```
bin/streamctl sandbox create
export SY_NAMESPACE=sbx1 PGDATABASE=sy_sbx_1      # the line create printed
bin/streamctl dev seed
bin/streamctl deploy --all
bin/streamctl up --only sy-orders,sy-payments,sy-audit,sy-api
bin/streamctl produce orders.v2 --schema-version 4 @dev/fixtures/orders.v2/v4-placed.jsonl
bin/streamctl produce orders.v2 --schema-version 4 @dev/fixtures/orders.v2/v4-invalid.jsonl
bin/streamctl produce orders.v2 --schema-version 2 @dev/fixtures/orders.v2/v2-older-writer.jsonl
```

Then look at what the sinks did with the tools you would use on the deployed environment:

```
bin/streamctl inspect-dlq orders-sink --reason invalid
bin/streamctl groups lag orders-sink
bin/streamctl verify-sink orders
curl -s localhost:8300/v1/orders/DEV-O-40002 | jq .
```

A version the sandbox's registry does not have yet is registered by `deploy --component
schemas`; `produce` refuses a version that is not registered (`schemas show orders.v2-value
--versions` lists them). Producing a file twice produces its records twice: the sinks must land
them once (ADR 0002, idempotent sinks), which is a test in itself.

## Keeping them true

`go test ./internal/streamctl/` encodes every file with the schema version its name gives,
decodes it with the generated reader and checks what the table above says of it (ids, stores,
currencies, totals, reason codes). The orders' validity is checked against `db/seed/dev.sql` by
`go test -tags integration ./internal/orders/`. A schema change that breaks a fixture fails there,
not in someone's sandbox.

Add a case as a new file rather than editing one: runbooks and notes refer to these by name.
