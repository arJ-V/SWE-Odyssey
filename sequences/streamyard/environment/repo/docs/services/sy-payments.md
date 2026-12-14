# sy-payments

Lands the payment events payments sends on `payments.v1` in `payments`: one row per payment,
with its latest status. Customer service reads it under an order; `GET /v1/payments` and its
summary read it for the payments team's questions.

| | |
|---|---|
| Group | `payments-sink` |
| Reads | `payments.v1`, six partitions keyed by order (ADR 0015), produced by payments from our contract `payments.v1-value` (docs/integrations/payments.md) |
| Writes | `payments` |
| Dead letters | `dlq.payments-sink` |
| Code | `cmd/sy-payments/main.go`, `internal/payments/sink.go` |
| Verify | `bin/streamctl verify-sink payments` |
| API | `GET /v1/orders/{id}/payments`, `GET /v1/payments`, `GET /v1/payments/{id}`, `GET /v1/payments/summary` |

It is the plainest consumer we have, and the one to copy: `procs.Main`, a `codec.Reader` of the
generated contract type, validation, an idempotent upsert, and the runner (ADR 0002, 0003).

## Landing an event

- Decoded with `codec.NewReader[avropayments.Payment]`, which resolves every writer version of
  `payments.v1-value` into our latest (the development fixtures have v1 and v4 records).
- `payments.Validate`: a payment id and an order id, a positive amount, a currency the
  `currencies` table knows. An event that fails is dead-lettered with reason `invalid`.
- The row is upserted by `payment_id`, and an event replaces the stored status only when its
  `occurred_at` is not older than the stored one: events of one payment may arrive out of order
  across a producer's retries, and the latest by event time wins (ADR 0004). Landing an event
  again changes nothing (ADR 0002).
- The currencies are read once at start; a currency added to the reference data needs a restart.
- Pool: 4 connections.

## Operating it

- `bin/streamctl lag payments-sink`, `bin/streamctl groups report payments-sink`.
- `bin/streamctl verify-sink payments` compares each payment's latest status, amount and order
  with a fold of the topic.
- Debugging what an event decodes to: `bin/streamctl inspect payments.v1 --key <order id> --decode`
  joins no group (ADR 0027). Never start a second `sy-payments` outside a sandbox
  (docs/postmortems/2026-06-23-rebalance-storm.md).
