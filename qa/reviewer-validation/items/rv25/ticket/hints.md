# What a teammate would tell you before you start

- Retiring a metric is a registry operation (ADR 0001): move the entry from `metrics` to
  `retired` in `contracts/metrics.yaml` (keeping `unit` and `hour`, adding `retired_on`) and run
  `bin/fleetctl verify`. Rule `H1-metric-registry` then lists every place that still handles it:
  ingest's ranges, the aggregator's and the rollup's tables, the query function's tables (which
  must now list it under `RETIRED`), the row in `docs/api/query.md` (status `retired`, `-` per
  minute), and the alert rules that use it. The query function already serves `RETIRED` metrics
  with the flag; ingest has no notion of a retired metric yet and would reject the field as
  `unknown_metric`.
- A rule can only alarm on a metric with `cloudwatch: true` in the registry, and the
  aggregator's `PUBLISHED` table must agree. `rssi` is not published today.
- Thresholds referred to by `threshold_ref` must exist under `thresholds` for all twelve models
  in `config/models.yaml` (rule `H2-threshold-refs`), and all models must have the same set of
  keys (rule `H4-managed-config`). `fleetctl deploy config` creates the new parameters.
- The alert compiler only creates and updates. It never deletes, so the alarms of a deleted
  rule stay in the account, and alarms must not be deleted by hand or by other code
  (rule `H2-alert-rules`). The compiler owns every `fp-` alarm: teach it to remove the ones no
  rule produces.
- Components to deploy: `config`, `ingest_api`, `aggregator`, `rollup`, `query_api`, `alerts`.
