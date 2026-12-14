# ADR 0002: Consumers and the runner

Status: accepted (2025-09). Changelog at the end.

## Context

Early consumers were hand-written `kgo` loops with autocommit. Each had its own idea of when an
offset was safe to commit, and two of our incidents (see docs/postmortems/) were records committed
before their rows existed, or rows written twice after a crash. Every consumer needs the same few
decisions made the same way.

## Decision

Every consumer runs on `pkg/consume`.

1. **`consume.Run(ctx, cfg, handler)`.** The handler gets one record and returns nil once the
   record's effect is durable. The runner commits a record's offset only after its handler
   returned nil (commit after write). Marked offsets are committed every second, and when the
   group takes partitions away (revoke), so a partition moves to another member at the last
   record its old owner finished.
2. **Assignment is eager.** On a rebalance every partition is revoked; each partition's worker
   finishes the record it is on (or is cancelled after ten seconds) before the commit and the
   re-join.
3. **One worker per partition.** A partition whose handler keeps failing holds only itself.
4. **Errors are transient unless the handler says otherwise.** A handler error is retried with
   backoff (200 ms doubling to 30 s), forever, logged at every attempt with the record's
   position. A handler that knows a record can never succeed wraps its error with
   `consume.Permanent(reason, err)`; the runner then hands the record to the consumer's dead
   letters (ADR 0003) and moves on once the letter is acknowledged. A consumer with no dead-letter
   writer never drops a record: its partition waits.
5. **Sinks must be idempotent.** After a crash, a revoke that missed its commit or a replay (ADR
   0009), the records since the last commit arrive again; landing a record twice must leave what
   landing it once left. Use a natural key (`INSERT ... ON CONFLICT`), not a serial id.
6. **Sinks that are not idempotent** (running totals, counters, anything that adds) use
   `consume.RunTx`: the records of a batch and the partition's next offset are written in one
   Postgres transaction (`sink_offsets`), and a partition starts at its row in `sink_offsets` when
   it is assigned. A partition with no row yet starts where the group's Kafka offsets are (or the
   start policy, if there are none). Kafka offsets are still committed after each batch so lag
   tools work, but they are never read back once a row exists.
7. **State from compacted topics.** `consume.Bootstrap` builds a table from a compacted topic: on
   a group's first start it reads partition 0 to the high watermark captured at start, then
   partition 1, and so on, then commits those watermarks and continues with `Run`. Arrival order
   during the bootstrap is therefore fixed.
8. **Names come from deploy/services.yaml** (ADR 0006): a consumer's group and topics are its
   service's entry, read through `pkg/topics`.

## Testing

`pkg/consume/consumetest` runs a consumer against franz-go's in-memory cluster (kfake): produce,
start, wait for commits, block handlers on a gate to hold a batch open, start a second member to
force a rebalance, cancel to simulate a crash. Use it for every sink's commit and replay
behaviour; a sandbox (ADR 0006) for the rest.

## Gate

| Rule | What it checks |
|---|---|
| `H2-commit-path` | no consumer group client (`kgo.ConsumerGroup`) and no offset commit outside `pkg/consume` |
| `H2-stateful-sink` | no accumulating `UPDATE ... SET x = x + ...` in a sink run by `consume.Run` |

Exemptions are listed in `tools/gate/allowlist.yaml` with a reason, and removed when the code
complies.

## Changelog

- 2025-09: the runner (points 1, 4, 5).
- 2026-02: one worker per partition (point 3); eager assignment (point 2).
- 2026-04: `RunTx` and `sink_offsets` (point 6); `Bootstrap` (point 7).
