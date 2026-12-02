# Architecture

FleetPulse has four paths. They share one stream and one set of conventions; the ADRs in
`docs/adr/` say why each convention exists.

## 1. Ingest

`POST /telemetry` on `IngestAPI` (stage `prod`) invokes `fp-ingest` with up to `max_batch`
readings. Ingest looks every device up in the registry (table `devices`), checks the reading
against the metric registry and the device model's configuration, and writes the valid readings
to the Kinesis stream `telemetry` with the device id as partition key. Order per device is
therefore the order of arrival at ingest. The contract is `docs/api/ingest.md`.

In this account ingest does not talk to Kinesis directly: its stream endpoint
(`STREAM_ENDPOINT_URL`) is the stream drill proxy, which forwards to the stream and lets
operations rehearse throttling (`docs/adr/0008-stream-drills.md`).

## 2. Aggregation

`fp-aggregator` reads the stream in batches of up to 50 records per shard (two shards, so two
invocations can run at the same time) and folds each reading into `readings_1m`: one item per
device, minute and metric. If an invocation fails, Lambda delivers the same batch again, up to
three more times. Metrics that the registry marks for CloudWatch are also published to the
namespace `FleetPulse`, one datapoint per reading.

`fp-rollup` runs every minute (rule `fp-rollup-every-minute`) and builds `readings_1h` from the
minute items. Minute items expire (`minute_retention_sec`, DynamoDB TTL on `expires_at`); hour
items are kept.

`fp-query` serves both tables: `GET /devices/{id}/readings` on `QueryAPI`
(`docs/api/query.md`).

## 3. Archive

`fp-archiver` reads the same stream with its own event source mapping and hands every reading
to the Firehose delivery stream `telemetry-archive`, which writes objects to
`s3://fp-archive/raw/`. The archive is the system of record: aggregates can be rebuilt from it,
and the analysts' export jobs read it by date prefix (`docs/adr/0007-archive-layout.md`).

## 4. Alerting

Alert rules are files in `alerts/`. `fleetctl deploy alerts` compiles them into CloudWatch
alarms, one per rule and active device, on the metrics the aggregator publishes
(`docs/adr/0002-alert-rules.md`). An alarm that changes state notifies the SNS topic
`fp-alerts`; the topic feeds the queue `fp-alert-events`; `fp-incident` consumes the queue and
keeps the `incidents` table, which the support desk works from.

## Configuration and the registry

- `contracts/metrics.yaml` is the list of metrics. Every function that handles metrics keeps
  the part it needs as a literal table (`services/<name>/metrics_table.py`), because functions
  ship without a YAML parser; `fleetctl verify` holds the tables, the API documentation and
  the alert rules to the registry (`docs/adr/0001-metric-registry.md`).
- Settings and per-model values live in SSM under `/fleetpulse/` and are read through
  `common/config.py` (`docs/adr/0004-managed-configuration.md`).
- The device registry is the table `devices`. `fp-seeder` owns writes to it
  (`tools/register_device.py`).

## Identities

Every function has its own role, `<function>-role`, whose inline policy is `iam/<function>.json`.
People and CI deploy as `ProvisioningOperator`. That identity can deploy and read everything but
cannot write to the stream, the aggregate tables, the incidents table, the alert topic and queue
or the archive bucket: data gets there through the pipeline, or through the functions that own
it (`docs/adr/0006-operator-tools.md`).
