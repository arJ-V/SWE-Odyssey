# What a teammate would tell you before you start

- Lambda delivers a batch of stream records again when an invocation of `fp-aggregator` fails or
  times out, and the failed attempt may already have applied part of the batch. The aggregator
  adds every record it is handed to `sum` and `count` with DynamoDB `ADD`. `ADD` is atomic, so
  concurrent updates are not lost, but it is not idempotent: a record that comes twice counts
  twice. `min` and `max` are conditional writes and do not care.
- The house rule is ADR 0005 (`docs/adr/0005-idempotent-aggregation.md`): every aggregate item
  keeps a high-water mark per shard, the attribute `hw_<shard id>`, holding the sequence number
  of the last record of that shard applied to the item. A record is applied only if its sequence
  number is above the mark, and the same conditional write advances the mark. The data model
  documents the attribute; nothing writes it today. Sequence numbers are long decimal strings:
  compare them as strings of equal length, not as DynamoDB numbers.
- Remembering sequence numbers inside one invocation does not help (the redelivery is a new
  invocation), and a marker item per record is not allowed: the minute table holds aggregates only.
- `last` has to be covered by the same condition, or an old record that comes again overwrites it.
- You can exercise redelivery yourself: `tools/replay_batch.py --device <id> --last 20` delivers
  a device's records to the aggregator again; `--first-only N` delivers a prefix.
- The archive is `s3://fp-archive/raw/YYYY/MM/DD/HH/...`. An object holds JSON documents one
  after the other with nothing between them, and it is filed under the time it was written,
  which can be the day after the readings were taken: read the day after the period as well and
  select by each reading's own `ts`.
- The deploy identity cannot write to the aggregate tables, so the recompute has to be a
  function with its own role (ADR 0006): `services/recompute/`, a component in
  `deploy/components/`, `iam/fp-recompute.json`. Tools must be described in a runbook, or
  `fleetctl verify` complains.
