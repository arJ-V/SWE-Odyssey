# sy-refunds

Lands the refunds payments sends on `refunds.v1` in `refunds`: what customer service shows under
an order, `GET /v1/refunds` lists, and the `refunds` section of finance's export reads (by the UTC
day of `created_at`, as payments books them; ADR 0011).

| | |
|---|---|
| Group | `refunds-sink`, with the replicas its entry in `deploy/services.yaml` gives |
| Reads | `refunds.v1`, three partitions keyed by order (ADR 0015), produced by payments from our contract `refunds.v1-value` (docs/integrations/payments.md) |
| Writes | `refunds` |
| Dead letters | as its entry says (`dlq:`) |
| Code | `cmd/sy-refunds/main.go`, `internal/refunds/` |
| Verify | `bin/streamctl verify-sink refunds` |
| API | `GET /v1/orders/{id}/refunds`, `GET /v1/refunds`, `GET /v1/refunds/{id}` |

## What a refund is

One event per refund; a refund is never changed after it is sent, and `refund_id` identifies it.
An order can have several refunds, including partial refunds of the same amount, so neither the
order nor the amount identifies one (docs/integrations/payments.md). Each refund has a reason code
from `reason_codes` (reference data, `db/seed/reference.sql`); the API returns its description.

## How it runs

Read `cmd/sy-refunds/main.go` and `internal/refunds/` before changing how refunds are landed: how
it consumes, when it commits and what it does with a batch are there. Where it is exempt from a
gate rule, `tools/gate/allowlist.yaml` says so and why.

## Operating it

- Position: `bin/streamctl lag refunds-sink`; with several replicas, `bin/streamctl groups report
  refunds-sink` shows which member holds which partition.
- Contents: `bin/streamctl verify-sink refunds` compares the table with the topic up to the group's
  committed offsets; `--from` and `--to` narrow it to a range of broker time.
- Reason codes are reference data in `db/seed/reference.sql`, which deploy's `seed` component
  upserts: a new code ships in a release before payments starts sending it, since a refund with an
  unknown code cannot be inserted (`refunds.reason_code` references `reason_codes`).
