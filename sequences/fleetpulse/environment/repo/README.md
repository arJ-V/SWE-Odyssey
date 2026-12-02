# FleetPulse

Telemetry for a fleet of field devices: gateways, meters, sensors and trackers. Devices post
readings; a stream feeds per-minute and hourly aggregates, alert rules and a long-term archive.

```
devices --POST /telemetry--> IngestAPI -> fp-ingest --> Kinesis `telemetry` (2 shards, key = device id)
                                                          |-> fp-aggregator -> readings_1m (per minute) -> CloudWatch metrics (FleetPulse)
                                                          |                        '-> fp-rollup (every minute) -> readings_1h
                                                          '-> fp-archiver -> Firehose `telemetry-archive` -> s3://fp-archive/raw/
CloudWatch alarms (compiled from alerts/*.yaml) -> SNS fp-alerts -> SQS fp-alert-events -> fp-incident -> incidents
QueryAPI GET /devices/{id}/readings -> fp-query -> readings_1m / readings_1h
```

## Working in this repository

| You want to | Command |
|---|---|
| Deploy everything | `bin/fleetctl deploy` (or `python3 deploy/deploy.py --all`) |
| Deploy one component | `bin/fleetctl deploy aggregator` (or `python3 deploy/deploy.py --component aggregator`) |
| List components | `python3 deploy/deploy.py --list` |
| Check the house rules | `bin/fleetctl verify` |
| Look at configuration | `bin/fleetctl config show [settings\|models/tk-200]` |
| Change configuration | `bin/fleetctl config publish settings/late_window_sec=600` |
| Look at one device | `bin/fleetctl show-device dev-0007` |
| Send readings | `tools/send_readings.py --device dev-0007 --metric temperature_c=21.5` |

Nothing reaches the account except through `deploy/`: a change is done when it is in the
repository, `fleetctl verify` passes, and the components it touches have been deployed.

## Layout

```
bin/fleetctl            the command-line tool (deploy, verify, config, show-device)
deploy/                 deploy.py, support.py (idempotent helpers), alerts_compiler.py, components/
services/<name>/        one directory per Lambda function (handler.handler)
common/                 code shared by the functions, packaged into every function
contracts/              metrics.yaml (the metric registry), reading.schema.json
alerts/                 alert rules, one file per rule, and their schema
config/                 settings and device models, the source of the SSM parameters
iam/                    one policy file per function role
gate/                   `fleetctl verify`: engine and one module per rule
tools/                  operator scripts
docs/                   architecture, data model, API contracts, ADRs, runbooks
tests/                  unit tests (python3 -m unittest discover tests)
```

### How a function is packaged

A function's zip is its `services/<name>/` directory at the top level (so the handler is
`handler.handler`) plus the directory `common/` under its own name. Nothing else is in the zip:
a function cannot read `contracts/`, `alerts/` or `config/` at run time, and its runtime
(python3.11) has boto3 and the standard library only. Functions reach AWS at `AWS_ENDPOINT_URL`.

### Components

| Order | Component | What it deploys |
|---|---|---|
| 10 | `config` | SSM parameters under `/fleetpulse/`, table `devices` |
| 20 | `stream` | Kinesis `telemetry`, the stream drill proxy (`fp-stream-drill`, `StreamDrillAPI`) |
| 30 | `aggregator` | table `readings_1m`, `fp-aggregator` on the stream |
| 40 | `rollup` | table `readings_1h`, `fp-rollup` on a one-minute schedule |
| 50 | `archive` | bucket `fp-archive`, Firehose `telemetry-archive`, `fp-archiver` on the stream |
| 60 | `ingest_api` | `fp-ingest`, `IngestAPI` (`POST /telemetry`, stage `prod`) |
| 70 | `query_api` | `fp-query`, `QueryAPI` (`GET /devices/{id}/readings`, stage `prod`) |
| 80 | `seed` | `fp-seeder`, and the seed data on a new account |
| 90 | `alerts` | SNS `fp-alerts`, SQS `fp-alert-events`, `fp-incident`, table `incidents`, the compiled alarms |

## Where to read more

- `docs/architecture.md`: the pipeline end to end
- `docs/data-model.md`: tables, keys, the archive
- `docs/api/`: the ingest and query contracts
- `docs/adr/`: why things are the way they are (metric registry, alert rules, device time,
  managed configuration, idempotent aggregation, operator tools, archive layout, stream drills)
- `docs/runbooks/`: how to operate it
