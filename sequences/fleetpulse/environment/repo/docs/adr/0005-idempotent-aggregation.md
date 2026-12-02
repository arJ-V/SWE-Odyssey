# ADR 0005: Aggregation is idempotent per stream record

Status: accepted

## Context

A stream consumer sees records more than once: Lambda delivers a batch again when an invocation
fails or times out, and the invocation may have applied part of the batch before it failed. Two
shards are consumed at the same time.

## Decision

Applying the same stream record twice must not change an aggregate.

- Every aggregate item keeps a high-water mark per shard: the attribute `hw_<shard id>` holds
  the sequence number of the last record of that shard that was applied to the item. A record is
  applied to an item only if its sequence number is above the item's mark for its shard, and
  applying it advances the mark in the same write.
- Sequence numbers are long decimal strings; within a shard a later record has a larger number.
- An item is changed with single conditional writes, never by reading it and writing it back,
  so overlapping invocations cannot lose each other's updates.
- No bookkeeping outside the aggregate item: the minute table holds aggregates only.

## Consequences

A record that arrives again is skipped item by item. The marks make an item a few dozen bytes
larger and need no cleanup.
