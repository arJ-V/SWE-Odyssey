# ADR 0027: Metrics come from durable state, not from counters in memory

Status: accepted (2026-10)

## Context

Until now the bridge was watched by people running `cdcctl status` and `cdcctl lag`, and by an
alert on the age of `meta.checkpoints`. The platform team's scraper keeps time series for every
other service on the hosts and has asked for the bridge's figures in the same form.

The usual way to instrument a process is counters in memory: increment on every batch, export on
every scrape. For this bridge that would mean numbers that start again at zero on every restart,
including every deploy, every fault-point drill (ADR 0015) and every on-call `cdcctl stop`. A
rate computed across a restart would be wrong. Worse, the counters would describe what *this
process* saw, while every question we ask is about what *the warehouse* holds. After a crash,
those two differ by exactly the batch the counters cannot see.

## Decision

The metrics (`BridgeMetrics.kt` in `modules/observe`) are computed at each collection from state
that is already durable:

| Family (`cdc_` prefix) | Read from |
|---|---|
| `bridge_up`, `info` | the caller, `meta.production`, `deploy/bridge.env` |
| `source_wal_lsn`, `slot_*` | `pg_current_wal_lsn()` and `pg_replication_slots`: every slot, as `cdcctl lag` lists them |
| `checkpoint_*`, `source_restored` | `meta.checkpoints` against the bridge's slot (the check `status` makes) |
| `batches_applied_total`, `transactions_applied_total`, `changes_applied_total`, `last_batch_*` | `meta.applied_batches`, per slot |
| `table_rows`, `table_changes_total`, `table_last_synced_timestamp_seconds` | `raw.<table>` and `hist.<table>_changes` for each `tables.yaml` entry |
| `skipped_changes_total` | `meta.skipped_relations` |
| `schema_drift_columns` | `Status.drift()`, when the caller can supply it |
| `scrape_error`, `scrape_duration_seconds` | the collector itself |

1. **Totals survive restarts.** A total is a count of durable rows, so a scrape after a restart
   reads the same total as the scrape before it. A rate across a deploy is correct.
2. **The page is the same from anywhere.** `cdcctl metrics` run beside a stopped bridge collects
   the same page the running bridge's endpoint serves (ADR 0028), plus drift, which needs the
   source's description. There is no second implementation to drift from the first.
3. **Positions are numbers.** Positions are exported as the 64-bit value the warehouse stores. The
   difference of two is bytes of WAL (ADR 0019), so a scraper can compute lag without parsing
   `X/Y`.
4. **One failed part does not blank the page.** The source and the warehouse are read separately
   (`SourceProbe.kt` and `Part`). When the source does not answer, the warehouse's families are
   still served and `scrape_error{part="source"}` is 1.
5. **Exposition is deterministic.** The Prometheus text format 0.0.4 (`Exposition.kt`), families
   sorted by name, samples by label values, integers exact. Two collections of the same state
   give the same bytes, which is what the tests compare.
6. **Counts, not contents.** The metrics count rows, changes and columns. They carry no values
   from the business tables, no keys, and no per-operation split of history. Drift is a count of
   columns per table. Which columns they are is in `cdcctl status`.

What is deliberately missing:

- **Commit-to-apply latency.** `_cdc_commit_ts` is the source's clock and `_cdc_synced_at` the
  bridge's (conventions). Their difference measures the two clocks as much as the bridge, so we do
  not publish it as a latency (postmortem `2025-08-synced-at-clock.md`). Lag is in bytes.
- **Per-batch timings.** They are in the bridge log, and a time series of them is a log search,
  not a metric.

## Consequences

- A collection costs a handful of catalog reads and one `UNION ALL` over the policy's tables.
  `MetricsServer` collects at most once every five seconds, whatever the scrape interval.
- Alerts are written on these families: slot retention and `wal_status` for disk, checkpoint age
  for a stalled bridge, `scrape_error` for a blind spot (runbook `metrics.md`).
- A new family names its durable source in the table above. A family that would need a counter
  in memory needs a new ADR.
