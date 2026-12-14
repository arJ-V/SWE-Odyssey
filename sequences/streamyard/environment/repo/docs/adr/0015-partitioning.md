# ADR 0015: Partitioning and keys

Status: accepted (2025-08).

## Decision

Records are keyed so that everything that must be read in order shares a partition, with the
Kafka default partitioner (murmur2 of the key):

| Topic | Key | Why |
|---|---|---|
| `orders.v2`, `orders.json` | store id | a store's orders in order (daily totals, windows) |
| `refunds.v1`, `payments.v1` | order id | an order's money events in order |
| other teams' topics | as their owners define | see `docs/integrations/` |

A partition count is never changed in place (it would move keys between partitions); a topic that
needs more partitions is replaced by a new topic.
