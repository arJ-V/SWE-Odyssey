# ADR 0022: Metric names and the exposition

Status: accepted (2026-05). Changelog at the end. Extends ADR 0013.

## Context

ADR 0013 did not say what a metric name looks like or what a label may hold. We soon had three
names for retries in three processes, and a gauge labelled by order id that grew until the
monitoring system dropped the process's scrapes.

## Decision

1. **Names.** Lower snake case, `<area>_<what>[_<unit>]`, as `pkg/metrics` takes them, without
   the prefix: the exposition adds `sy_` to every name (`metrics.Prefix`). A counter ends in
   `_total`; a duration is in seconds and ends in `_seconds`; a size ends in `_bytes`. The area is
   the package that owns the metric: `consume_` for the runner, `api_` for the read API,
   `export_` for the finance export.
2. **One label, `key`, with few values.** `metrics.Inc(name, key)`, `Add`, `Set` and a
   histogram's `Observe` take one label value. It is a logical name (a topic, a group, a route,
   a reason) without a sandbox's namespace, so a sandbox's processes and production's add up
   under the same series in a dashboard that wants them to. Never an id of a record, a customer or
   a payment, never an error message: anything whose values keep growing.
3. **The runner's metrics are everyone's.** Every consumer on `pkg/consume` has them, keyed by the
   topic's logical name:

   | Series | Type | Counts |
   |---|---|---|
   | `sy_consume_records_total` | counter | records whose handling finished (landed or dead-lettered) |
   | `sy_consume_retries_total` | counter | handler failures that will be retried |
   | `sy_consume_errors_total` | counter | handler failures (each retry counts again) |
   | `sy_consume_dead_letters_total` | counter | letters sent; key `<topic> <reason>` |

   A process adds its own under its area. A metric that every consumer would want belongs in the
   runner, not copied into each sink.
4. **Counters are process-wide and never reset** in a running process; a restart starts them at
   zero, which `rate` and `increase` treat as a counter restart. Tests compare a counter before and
   after, never its absolute value.
5. **Histograms for durations and sizes**, made once per process with `metrics.NewHistogram(name,
   help, buckets)` (`metrics.DefBuckets` for latencies, 5 ms to 10 s) and observed with
   `Observe(key, v)` or `ObserveSince(key, start)`. A duration is the process's own clock, which
   the `C1-time` gate rule keeps out of consumer code (ADR 0004): a sink does not time itself, and
   a latency every consumer would want is measured in the runner.
6. **One endpoint.** Every process serves `metrics.TextHandler` on `SY_METRICS_ADDR`: the full
   text format (HELP and TYPE lines, escaping as the format says, histograms as `_bucket`, `_sum`
   and `_count`). `metrics.ParseText` reads a scrape back. With an endpoint, a consumer process
   also publishes its group's lag every 30 s (`sy_consumer_lag`, `kafkax.PublishLag`), and the read
   API times its resources (`sy_api_request_seconds`) and counts its 5xx answers
   (`sy_api_errors_total`).
7. **Alerts** (`deploy/alerts.yaml`, ADR 0013): a CamelCase name used once, `severity: page` or
   `ticket`, a `for` duration, a one-line summary, and a runbook under `docs/runbooks/` that
   exists. The expression names the series as exposed (with `sy_`) and uses the part of PromQL
   `pkg/metrics` evaluates: a series compared with a number, `rate(...)` or `increase(...)` over a
   range. `go test ./pkg/metrics` loads the file and checks every alert
   (`TestTheRepositorysAlertsAreValid`), and drives a consumer on `consumetest` into a retrying
   state to check which alerts would fire (`TestConsumerAlertsFollowTheRunnersCounters`).
   `streamctl alerts --scrape URL` evaluates them against a running process's endpoint.

## Consequences

- The single-label scheme cannot select a dead-letter reason without matching on the key's text;
  a second label would need every alert and dashboard reviewed, and is not planned.
- Changing a metric's name is a change to the alerts and the dashboards in the same release.

## Changelog

- 2026-05: first version.
- 2026-08: histograms, `TextHandler` and alert checks in `go test` (points 5-7).
- 2026-12: one endpoint (the old one-line-per-series handler removed); lag, API timings and API
  errors exposed; `streamctl alerts`.
