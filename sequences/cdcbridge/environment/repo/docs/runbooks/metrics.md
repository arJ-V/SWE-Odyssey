# Runbook: metrics and alerts

The bridge serves its metrics on a loopback endpoint while it streams (ADR 0028), and `cdcctl
metrics` gives the same page from any working tree, with the bridge running or not (ADR 0027).
This runbook holds the rules for reading the page and for writing alerts on it. The family list is
in `BridgeMetrics.kt`. Everything on the page is also on a screen people already know: `cdcctl
status`, `cdcctl lag` and `cdcctl source slots`.

## Reading the page

- `cdcctl metrics` prints the text format. `--table` prints one aligned line per sample, and
  `--only cdc_slot_` keeps one prefix. `--from http://host:port/metrics` reads another bridge's
  endpoint, a rehearsal's for example.
- With the bridge stopped, `cdcctl metrics` collects locally from the warehouse (read-only) and
  the source. It also includes `cdc_schema_drift_columns`, which needs the source's description.
  `cdc_bridge_up` is then 0.
- Positions (`*_lsn`) are the stored 64-bit numbers. The difference of two is bytes of WAL
  (ADR 0019). `cdc_slot_lag_bytes` and `cdc_slot_retained_bytes` already are byte counts.
- Totals (`*_total`) count durable rows: batches, transactions and changes recorded in `meta`,
  and changes in `hist`. They do not reset on a restart, so a rate across a deploy is correct.

## Rules for alerts

- **Alert on what a person must act on.** Every alert names the runbook its responder opens.
  An alert nobody acts on is deleted, not muted.
- **Disk: retention, not lag.** Alert on `cdc_slot_retained_bytes` per slot, against what the
  source's disk can hold, and on `cdc_slot_wal_status` reaching `unreserved` or `lost`. The
  responder opens `slot-hygiene.md`. Lag alone is not an alert. A bridge stopped for a deploy
  lags, and that is expected.
- **Every slot, every role.** The page lists every slot of the cluster with its role label. Alerts
  on our slots (`bridge`, `rehearsal`) page us. Alerts on `other` slots go to the storefront DBAs'
  channel, never to our pager. We do not act on their slots (`slot-hygiene.md`).
- **A stalled bridge: checkpoint age.** `time() - cdc_checkpoint_updated_timestamp_seconds`
  above the quietest expected gap at the source, while `cdc_bridge_up` is 1. The shop writes
  every few minutes in business hours and rarely at night, so the threshold differs by hour. The
  responder opens `on-call-scenarios.md`.
- **Freshness on one clock.** `cdc_table_last_synced_timestamp_seconds` is the bridge host's clock.
  Compare it only with the scraper's clock on that same host (ADR 0030, postmortem
  `2025-08-synced-at-clock.md`).
- **Blind spots are alerts too.** `cdc_scrape_error` at 1 for a part means that part of the page
  is missing, not zero. An alert on a family that is missing must not read as healthy.
- **No alert on drift counts.** `cdc_schema_drift_columns` tells the data team that the shop changed
  a table. That is a review for the next working day (runbook `policy-review.md`), not a page.
- **No alerts on business numbers.** Row counts per table are on the page for capacity
  planning. A report owner who wants an alert on a business figure gets a dq rule with an owner
  (ADR 0026), not a metric threshold.

## Rules for the endpoint

- The production bridge host sets a fixed `CDC_METRICS_ADDR` in its environment, on loopback,
  and the host's scraper reads it there. Working trees and rehearsals keep the default free port
  and are never scraped by production's scraper.
- `CDC_METRICS_ADDR=off` is for a bridge that must not open a listener at all, such as a test.
  It is not a fix for a scraper that misbehaves.
- The endpoint collects at most once every five seconds. A scraper that polls faster gets the same
  page. Do not lower the interval to "get fresher numbers": the numbers move once per batch.

## Adding a family

A new family states its durable source (ADR 0027), comes with a test in `MetricsCollectorTest` on
a scratch warehouse, and is listed in `BridgeMetrics.kt`'s table. If the figure is only in the
bridge's memory, it is a log line, not a metric.
