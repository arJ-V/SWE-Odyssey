# ADR 0018: Metrics and alerts

Status: accepted (2026-02). Code: `pkg/metrics`, `internal/metrics`, `cmd/relay-exporter`. Tool:
`relayctl top`. Rules: `deploy/alerts.yaml`.

## Context

On-call learned about backlogs from customers. The only view of the running system was a set of
saved SQL queries that each engineer kept in their own notes.

## Decision

- **Process metrics.** Each long-running process serves its own counters and gauges in the
  Prometheus text format on `RELAY_METRICS_ADDR` (`pkg/metrics`; nothing is served without the
  variable). Examples: replay jobs' sends, the meter's counted rows, the audit exporter's
  acknowledged entries, the portal's requests and errors.
- **Database metrics.** What no single process knows comes from the database: deliveries per
  state, in-flight deliveries per dispatcher, breakers per state, the change relay's lag, singleton
  leases and their holders, open replay jobs, failing sinks, pending usage exports, and each
  tenant's share of the latest dispatches. `relay-exporter` reads them every 10 s and serves them;
  it only reads.
- **No database clock.** Every query that needs a time takes it from the platform clock or real
  time as ADR 0007 says, never `now()`.
- **Alerts.** `deploy/alerts.yaml` holds the alert rules, each with a severity (`page` or `ticket`)
  and the runbook that answers it.
- **`relayctl top`.** The same numbers for a person at a terminal: the latest dispatches by tenant,
  deliveries in flight per process, breakers, singleton leases with who holds them and until when,
  and the background work.

## Alternatives considered

- **Instrument the dispatcher's loops directly for everything.** Each process would report its own view,
  and none sees the whole: per-tenant shares and leases are facts about the database, not a process.
  Process metrics cover what each process does; the exporter covers what the database holds.
- **Use the database's own statistics.** They describe the database, not relaybox's states.

## Consequences

- A new background process exposes its progress as a metric and gets an alert for "no progress".
- Shares in `top` and `relay_dispatch_share` are over the latest N dispatches, not over time, so
  they mean the same on a system whose platform clock is moved by hand.
