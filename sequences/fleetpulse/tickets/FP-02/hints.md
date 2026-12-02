# What a teammate would tell you before you start

- A metric exists in five places and `bin/fleetctl verify` holds them together (rule
  `H1-metric-registry`, ADR 0001). The source is `contracts/metrics.yaml`: unit, range, the
  per-minute aggregations, the hourly aggregations, and whether it goes to CloudWatch. Functions
  cannot read that file at run time, so ingest, the aggregator, the rollup and the query function
  each keep a literal copy of what they need in their own `metrics_table.py`, and the metric
  table in `docs/api/query.md` is checked too. Add the registry entry first and run `verify`:
  it lists every place that now disagrees.
- The tables only declare. `last` is in the list of allowed aggregations but nothing implements
  it yet: the aggregator has to store it per minute and the rollup has to carry it to the hour.
- Aggregate items are changed with single conditional writes (the existing `min`/`max` code is
  the pattern). Reading an item, computing the new minimum in Python and writing it back loses
  updates when two invocations overlap.
- Alarms are never created with the API or by a script. An alert is a file in `alerts/`
  (fields in `alerts/_schema.yaml`); `bin/fleetctl deploy alerts` compiles the rules into one
  alarm per rule and active device, named `fp-<rule>-<device_id>`. A rule may only use a
  metric that the registry publishes to CloudWatch (`cloudwatch: true`), and the aggregator's
  list of published metrics has to agree with the registry.
- Components to deploy after the change: `ingest_api`, `aggregator`, `rollup`, `query_api`,
  `alerts`.
