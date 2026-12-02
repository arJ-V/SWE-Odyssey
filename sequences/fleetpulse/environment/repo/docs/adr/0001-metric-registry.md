# ADR 0001: One registry for metrics

Status: accepted

## Context

A metric touches five places: ingest validates it, the aggregator folds it into minutes, the
rollup builds hours, the query API serves it, and alert rules alarm on it. Twice we shipped a
metric that was aggregated but could not be queried, and once an alert on a metric that was
never published.

## Decision

`contracts/metrics.yaml` is the only list of metrics. An entry gives the unit, the valid range,
the per-minute aggregations (any of `avg`, `min`, `max`, `sum`, `last`), the hourly aggregations
and whether the metric is published to CloudWatch.

Functions ship without a YAML parser, so each function that handles metrics keeps the part of
the registry it needs as a literal table in `services/<name>/metrics_table.py`. The tables are
copies; the registry is the source. `fleetctl verify` (rule `H1-metric-registry`) fails when

- a table, the metric table in `docs/api/query.md` or an alert rule names a metric or an
  aggregation that the registry does not have, or
- a registered metric is missing from ingest, the aggregator, the rollup, the query API or the
  documentation, or is there with different aggregations or a different range.

An hourly `min`, `max` or `last` is built from the minute aggregate of the same name, so the
registry may only list it per hour when it is also kept per minute.

### Retiring a metric

A metric that is no longer collected moves from `metrics` to `retired` in the registry, keeping
its unit and hourly aggregations and gaining `retired_on`. From then on nothing new is accepted,
aggregated, rolled up or published for it and no alert rule may use it, but its hourly history
stays queryable: the query API keeps it in its `RETIRED` table and flags its responses, and the
documentation keeps its row with status `retired`. The verify rule checks all of that.

## Consequences

Adding, changing or retiring a metric is one registry edit plus the tables and documents the
gate then points at. The gate reads files only; it does not prove that the code behind a table
does the right thing.
