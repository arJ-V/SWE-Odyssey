# parcelgrid

Parcel tracking for a regional courier. Scanners in hubs, depots and vans emit events; parcelgrid
stores them, works out where every parcel is, tells customers and billing, and answers the
public tracking API.

```
scanners -> Kinesis `scan-events` -> pg-enricher -> DynamoDB `parcelgrid` --stream--> pg-projector
                                         |                    ^                           |
                                 `quarantine-queue`           |                 SNS `parcel-status`
                                                         pg-tracking              /            \
                                                    (REST API TrackingAPI)  `notify-queue`  `billing-queue`
                                                                             pg-notifier      pg-billing
```

## Working in this repository

```sh
bin/gridctl deploy                       # everything (python3 deploy/deploy.py --all)
bin/gridctl deploy --component enricher  # one component (python3 deploy/deploy.py --component enricher)
bin/gridctl verify                       # the house rules, checked against the repository
bin/gridctl rebuild --list               # projections and backfills; `rebuild <name>` runs one
bin/gridctl show-parcel PG-000123        # a parcel's items
python3 deploy/deploy.py --list          # components in deploy order
```

The AWS endpoint, region and credentials come from the environment (`AWS_ENDPOINT_URL`,
`AWS_DEFAULT_REGION`, `AWS_SHARED_CREDENTIALS_FILE`); the `aws` CLI works as it is.

A change is done when `gridctl verify` passes and the change is deployed with `deploy.py`. What
runs in the account is what the repository packages: do not upload code or change resources by
hand.

## Layout

| Path | What |
|---|---|
| `bin/gridctl` | the command-line tool |
| `deploy/` | `deploy.py`, the helpers in `support.py`, one module per component in `components/` |
| `services/<name>/` | one directory per Lambda function: `handler.py`, `service.yaml`, its own files |
| `common/` | code shared by all functions and tools (clients, envelope, publisher, YAML reader) |
| `model/` | the data model: status graph, entities, table access |
| `schemas/<type>/v<N>.json` | the envelope schema of every event type and version |
| `projections/` | derived data: the registry and one module per projection |
| `config/` | parameters, routes, topic subscriptions |
| `iam/<function>.json` | the inline policy of each function's role |
| `gate/` | the rules behind `gridctl verify` |
| `tools/` | operator scripts |
| `docs/` | `architecture.md`, `keys.md`, decisions in `adr/`, procedures in `runbooks/` |

## How functions are packaged

A function's package is its `services/<name>/` directory at the top level (the handler is always
`handler.handler`) plus the shared directories `common/`, `model/`, `schemas/`, `projections/`
and `config/` under their own names. Nothing else: no third-party packages, only what the Lambda
runtime ships (Python 3.11, boto3). A change under a shared directory is a change to every
function, and each function runs it only after its component is deployed.

| Component | Deploys |
|---|---|
| `store` | table `parcelgrid`, pg-janitor |
| `labels` | bucket `pg-labels` |
| `ingest` | stream `scan-events` |
| `status_topic` | topic `parcel-status`, `notify-queue`, `billing-queue`, their subscriptions, pg-notifier, pg-billing |
| `enricher` | `quarantine-queue`, pg-enricher and its stream mapping |
| `projector` | pg-projector and its table-stream mapping, pg-rebuilder |
| `tracking_api` | pg-tracking, REST API `TrackingAPI` |
| `seed` | pg-seeder, the reference data set, backfills and projection rebuilds |

## Trying things out

`tools/emit_scan.py` puts a scan on the stream as a scanner would; `gridctl show-parcel` and the
tracking API show the result. The reference data set (300 parcels, `PG-000001` to `PG-000300`,
on routes `RT-101` to `RT-105`) is loaded by the `seed` component.

```sh
tools/emit_scan.py --parcel PG-900001 --type registered --route RT-101
tools/emit_scan.py --parcel PG-900001 --type in_transit --facility HAM-H1
bin/gridctl show-parcel PG-900001
```

The tracking API is REST API `TrackingAPI`, stage `prod`:
`$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/parcels/<parcel id>` (the api id is in
`aws apigateway get-rest-apis`; the `tracking_api` component prints the URL when it deploys).

The table, the internal queues and the status topic are written by the functions only. From a
workstation you can read everything, put scans on the stream, and run the tools.
