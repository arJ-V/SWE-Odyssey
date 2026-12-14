# streamyard

**Kafka-style streaming pipelines for a grocery marketplace.** The repository is about 1.38 M characters: eight consumers, a house runner, an Avro codec, dead-letter topics (DLQs) and `streamctl`. Production is behind a wall: retained topic history, consumer-group offsets and a schema registry with other teams' versions, plus a Postgres snapshot. Data repairs must ship as ops steps in the release ledger. House rules met early (two-step enum changes, pre-phase steps, DLQ conventions, Postgres-kept offsets) return later.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `streamctl`.

| Ticket | Title | What it asks |
|---|---|---|
| SX-01 | Evolve the order schema | Add scheduled delivery, promised window, loyalty id; replace the coupon with a promotions list everywhere. |
| SX-02 | Refunds counted twice | Record each refund exactly once across rebalances and re-reads; remove existing duplicates. |
| SX-03 | Shipment events into the warehouse tables | New consumer keeping one row per shipment from the topic's first event, served by the API. |
| SX-04 | Retire the kiosk JSON orders topic | Delete the old JSON topic, consumer and group without losing anything still in flight. |
| SX-05 | A partition stuck since Saturday | Unblock a stalled partition; only truly unreadable messages go to dead letters. |
| SX-06 | Live stock levels from the compacted inventory topic | Build per-warehouse stock lines from a compacted topic; withdrawn SKUs disappear; serve through the API. |
| SX-07 | Per-minute order totals | Per-store totals per minute of sale time from 18 November; late sales dead-lettered. |
| SX-08 | A replay doubled the daily totals | Make daily totals replay- and crash-safe, repair doubled days, restart the consumer. |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
