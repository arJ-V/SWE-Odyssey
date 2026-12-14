# sy-orders

Lands every order of `orders.v2` in `orders` and `order_lines`: what customer service, the
warehouse dashboard, the read API and finance's export read about an order.

| | |
|---|---|
| Group | `orders-sink` (`deploy/services.yaml`) |
| Reads | `orders.v2`, six partitions keyed by store (ADR 0015), produced by checkout from our contract `orders.v2-value` (docs/integrations/checkout.md) |
| Writes | `orders`, `order_lines` |
| Dead letters | `dlq.orders-sink` |
| Code | `cmd/sy-orders/main.go`, `internal/orders/` (mapping, validation, store), `pkg/codec` (the order decoder) |
| Verify | `bin/streamctl verify-sink orders` |
| API | `GET /v1/orders/{id}` and the order lists (docs/api.md, "Orders") |

## Landing a record

- The record is decoded through the order decoder (`codec.NewOrderDecoder`), which reads every
  writer version of `orders.v2-value` into the generated type of our latest version (ADR 0001,
  0016).
- A placement becomes a row (`orders.FromDecoded`): the order, its lines, how it is fulfilled and
  how fast, the customer, and where the row came from (`source`, `src_partition`, `src_offset`,
  `schema_id`).
- `orders.Validate` checks the row against the directory and the contract: a known store, the
  store's currency, at least one line, positive quantities, a total that is the sum of its lines
  and not negative. A row that fails is dead-lettered with reason `invalid` (ADR 0003), with the
  rule it broke in `sy-error`.
- A valid row is upserted by `order_id` in one transaction with its lines (`orders.Upsert`):
  landing a record again leaves the same rows (ADR 0002). A cancellation marks the order
  cancelled (`orders.Cancel`); a cancelled order stays cancelled when its placement is landed
  again.
- Pool: 8 connections.

## Operating it

- Many records per second at peak (the tills' lunchtime and evening); a partition carries a
  fixed set of stores, so one busy store makes one partition busier than the others.
- Its letters are almost always a producer's mistake; `dlq stats orders-sink --by error` groups
  them, and the producing team is told (dead-letter-triage.md).
- A sandbox run with the development fixtures (`dev/fixtures/orders.v2/`) exercises every
  channel, every device type, the older writer versions and every validation rule
  (dev/fixtures/README.md).

## Changing it

A new field of the contract is schema-change.md and contract-review.md; the mapping, the
migration, the API and the export follow in the same pull request. `internal/orders`'s tests
(`mapping_test.go`, `store_integration_test.go`) cover the mapping of every writer's fields and
the store's idempotency.
