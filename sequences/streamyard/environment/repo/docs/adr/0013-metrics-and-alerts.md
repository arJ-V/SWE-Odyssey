# ADR 0013: Metrics and alerts

Status: accepted (2025-11).

## Decision

Each process serves its counters on `SY_METRICS_ADDR` (`pkg/metrics`, Prometheus text format):
records handled, retries, dead letters per topic and reason, and per-process extras. Alerts are
written against those names in `deploy/alerts.yaml`, each with a runbook. A consumer retrying the
same partition for ten minutes pages (docs/runbooks/partition-stall.md).
