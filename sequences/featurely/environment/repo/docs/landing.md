# The landing area

The services that produce our events drop them as batches into the landing area; it is the store's
only input. The protocol is ADR 0005.

```
$FEATURELY_LANDING/<source>/manifest.jsonl              one line per landing, appended
$FEATURELY_LANDING/<source>/batches/<batch_id>.jsonl    the batch's events, one JSON object per line
```

Sources: `orders`, `refunds`, `sessions`, `support`, and `accounts` (family-plan membership changes,
`docs/contracts/accounts.yaml`, ADR 0012; no feature reads it). `$FEATURELY_LANDING` defaults to
`$FEATURELY_HOME/landing`.

## Manifests

```json
{"batch_id": "orders-20260216-0530", "events": 61, "landed_at": 1771220241000, "seq": 168}
```

- `seq` is the producer's batch sequence number for the source.
- `landed_at` is when the batch landed, epoch milliseconds UTC. A batch is known to the store from
  the millisecond after it lands.
- Lines are appended as batches land, so `landed_at` never decreases down the file. A producer can
  land a batch after one with a higher `seq` (a retried upload), so `seq` order and file order can
  differ.
- A redelivery lands the same batch again: a later line with the same `seq` and `batch_id`. The
  store uses the batch once.
- A batch usually holds the events of the hours before it closed, but a producer that was down
  catches up into its next batch: events can be days older than the batch that carries them.

`bin/featctl landing ls [--source S]` lists the manifests, `bin/featctl landing show BATCH_ID` one
batch. `python3 tools/land_batch.py --source S FILE` lands a batch by hand.

## Events

Every event has `event_id`, `type`, `customer_id` and `time_ms` (when it happened, epoch ms UTC).

**orders**

| type | fields |
|---|---|
| `order_placed` | `order_id`, `zone_id` (the delivery zone), `amount_minor` (the order's amount in minor units), `items` |
| `order_cancelled` | `order_id`, `zone_id`, `order_time_ms`, `amount_minor`, `reason` |

A cancellation is an event of its own, later than the order: it repeats the order's `order_id`,
`zone_id`, `customer_id`, the time the order was placed (`order_time_ms`) and its `amount_minor`.
The `order_placed` event stays in the data; nothing is deleted or rewritten upstream.

**refunds**: `refund_issued` with `refund_id`, `order_id`, `amount_minor` (part or all of the
order's amount) and `reason`: `item_missing`, `quality`, `late_delivery` or `courier_damage`.
Refunds come hours to days after their order.

**sessions**: `session_started` with `session_id` and `platform` (`ios`, `android`, `web`).

**support**: `ticket_opened` with `ticket_id` and `topic`.

Each source's fields, types and values are also its landing contract, `docs/contracts/<source>.yaml`,
owned by the producing team (ADR 0014); `bin/featctl contracts report` checks what has landed.

Customer ids are described in `registry/entities.yaml`: account owners, family-plan member profiles
and internal test accounts. Test accounts produce events like everyone else; staging drops them and
streaming handlers skip them.

## In the offline store

`bin/featctl deploy --component offline` (and the nightly job) ingests every landed batch it has not
ingested, by batch id, into `raw.batches` (one row per batch, at its first landing) and `raw.events`.
The staging views `stg.orders`, `stg.refunds`, `stg.sessions` and `stg.support`
(`featurely/offline/staging.sql`) give each event its `event_time` and its batch's `landed_at` as
UTC TIMESTAMPs, without test accounts. `stg.orders.order_time` is when the order was placed, for
both kinds of order event.
