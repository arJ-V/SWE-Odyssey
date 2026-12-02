# fleetpulse

<!-- sequence: fleetpulse | ticket prefix: FP | tool: fleetctl -->

| | |
|---|---|
| Sequence id | `fleetpulse` |
| Ticket prefix | `FP` |
| Tool | `fleetctl` |
| LocalStack services | `apigateway,cloudwatch,dynamodb,events,firehose,iam,kinesis,lambda,logs,s3,sns,sqs,ssm,sts` |
| Time budget | 1800 s per ticket |

Telemetry for a fleet of field devices. Devices post readings; a stream feeds per-minute and
hourly aggregates, alert rules and a long-term archive. The sequence fixes lossy ingest, adds a
metric, makes aggregation safe under retries and late data, moves thresholds into managed
configuration, removes a metric, and ends by repairing the archive.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `ingest_api` | REST API `IngestAPI` (stage `prod`), Lambda `fp-ingest` | `POST /telemetry` with up to 500 readings |
| `stream` | Kinesis `telemetry` (2 shards, key = device id) | Transport |
| `aggregator` | Lambda `fp-aggregator` on the stream, DynamoDB `readings_1m` (PK `device#day`, SK `minute#metric`, TTL) | Per-minute aggregates |
| `rollup` | Lambda `fp-rollup` on a one-minute schedule, DynamoDB `readings_1h` | Hourly aggregates |
| `archive` | Firehose `telemetry-archive` fed by Lambda `fp-archiver` on the stream, S3 `fp-archive` | Raw readings by day |
| `alerts` | CloudWatch metrics in namespace `FleetPulse`, alarms, SNS `fp-alerts`, Lambda `fp-incident`, DynamoDB `incidents` | Alerting |
| `config` | SSM parameters under `/fleetpulse/`, REST API `QueryAPI`, Lambda `fp-query` | Device models; `GET /devices/{id}/readings` |

Operator scripts in `tools/`: `send_readings.py`, `seed.py`. Seed: 60 devices of 12 models,
two days of readings.

## House mechanisms (build into the base)

- **H1 Metric registry.** `contracts/metrics.yaml` declares each metric: unit, valid range,
  per-minute aggregations (any of `avg`, `min`, `max`, `sum`, `last`), rollup rule, whether it is
  published to CloudWatch. `fleetctl verify` fails if the aggregator, the rollup, the query API's
  documentation or an alert rule mentions a metric or aggregation the registry lacks, and if a
  registered metric is unhandled by any of them.
- **H2 Alert rules.** `alerts/<name>.yaml` (metric, aggregation, threshold reference, period,
  dimensions) are compiled into alarms by `fleetctl deploy alerts`. Alarms are never created by
  hand. The compiler owns every alarm with the `fp-` prefix.
- **H3 Device time.** A reading belongs to the minute of its device timestamp. Readings up to
  `late_window_sec` old (parameter) are accepted and aggregated into their own minute; older
  ones are archived only.
- **H4 Configuration.** Per-model settings live in SSM under `/fleetpulse/models/<model>/`.
  Services read them through `common/config.py`, which caches for `config_ttl_sec`.
  `fleetctl config publish` writes values and bumps `/fleetpulse/config_version`; the cache
  reloads when the version changes.
- **H5 Idempotent aggregation.** Applying the same stream record twice must not change an
  aggregate. Each aggregate item keeps a per-shard high-water sequence number.

`fleetctl` subcommands at the base: `deploy`, `verify`, `config publish|show`, `show-device`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | `PutRecords` reports per-record failures in `FailedRecordCount` and the response list; it does not raise | Verifier-controlled fault proxy in front of the stream endpoint returns partial failures |
| P2 | TTL deletion is not immediate; expired items can still be read | Query path filters on `expires_at` regardless |
| P3 | A CloudWatch metric is identified by name plus its exact set of dimensions; an alarm on a different set sees no data | None |
| P4 | An alarm's treatment of missing data decides whether silence is `OK`, `ALARM` or `INSUFFICIENT_DATA` | If alarm evaluation is not emulated, `fp-alert-eval` Lambda in the repository evaluates compiled rules and the fact becomes a house rule |
| P5 | `GetParametersByPath` returns at most ten parameters per page | None |
| P6 | Firehose buffers before writing and concatenates records with no delimiter | None |
| P7 | A Kinesis-triggered Lambda retries a failed batch, so records are seen again | None |
| P8 | DynamoDB `ADD` is atomic but not idempotent; conditional updates are needed for min, max and once-only application | None |
| P9 | SNS can deliver a notification more than once | Verifier re-sends |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| FP-01 | debug | Readings lost at ingest under load | base |
| FP-02 | feature | Battery level metric and low-battery alert | FP-01 |
| FP-03 | debug | Hourly totals too high after retries | FP-02 |
| FP-04 | change | Late and out-of-order readings | FP-03 |
| FP-05 | change | Thresholds per device model from managed configuration | FP-02 |
| FP-06 | debug | Alerts that never fire and incidents that duplicate | FP-02, FP-05 |
| FP-07 | removal | Decommission the signal strength metric | FP-02, FP-04, FP-06 |
| FP-08 | incident | Archive unreadable and incomplete | FP-04, FP-07 |

Ticket specifications are in `tickets/`, one file per ticket.
