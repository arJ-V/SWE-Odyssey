# parcelgrid

<!-- sequence: parcelgrid | ticket prefix: PRC | tool: gridctl -->

| | |
|---|---|
| Sequence id | `parcelgrid` |
| Ticket prefix | `PRC` |
| Tool | `gridctl` |
| LocalStack services | `apigateway,dynamodb,dynamodbstreams,iam,kinesis,kms,lambda,logs,s3,sns,sqs,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

Shipment tracking for a courier. Scanners emit events onto a stream; an enricher writes them to
one DynamoDB table; projections and notifications hang off that table. The sequence fixes
ordering, adds an exception workflow and a route board, changes the event envelope, removes a
legacy status, and ends with a projection that has to be rebuilt correctly.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `ingest` | Kinesis stream `scan-events` (2 shards, partition key = parcel id) | Scanner events |
| `enricher` | Lambda `pg-enricher` with a Kinesis mapping, SQS `quarantine-queue` | Validates and writes events and parcel state |
| `store` | DynamoDB `parcelgrid` (PK, SK, GSI1PK, GSI1SK; stream with new and old images; TTL on `expires_at`) | Single table |
| `projector` | Lambda `pg-projector` on the table stream | Maintains derived items |
| `status_topic` | SNS `parcel-status`, SQS `notify-queue`, `billing-queue`, Lambdas `pg-notifier`, `pg-billing` | Fan-out |
| `tracking_api` | REST API `TrackingAPI` (stage `prod`), Lambda `pg-tracking` | `GET /parcels/{id}`, legacy `GET /parcels/{id}/poll` |
| `labels` | S3 `pg-labels` | Label files (unused by tickets; breadth) |

Operator scripts in `tools/`: `emit_scan.py` (puts a scan on the stream), `seed.py`. Seed:
300 parcels with 3 to 9 events each across 5 routes.

## House mechanisms (build into the base)

- **H1 Key grammar.** `docs/keys.md` and `model/entities.py` define every item type: parcel
  event `PK=PARCEL#<id>`, `SK=EVT#<occurred_at>#<source>#<seq>`; parcel state `PK=PARCEL#<id>`,
  `SK=STATE`. Every write goes through an entity class. `gridctl verify` fails on a raw
  `put_item` or `update_item` outside `model/` and on an entity without a documented grammar.
- **H2 Event envelope.** Events are `{v, type, parcel_id, occurred_at, source, payload}` with a
  schema at `schemas/<type>/v<N>.json`. A consumer must accept the current and the previous
  envelope version. `gridctl verify` fails if a consumer's declared `accepts` list (in its
  `service.yaml`) lacks either.
- **H3 Status graph.** `model/status_graph.yaml` lists statuses and allowed transitions. An event
  implying a transition outside the graph goes to `quarantine-queue` with a reason, and is never
  written. Adding a status means adding it to the graph, the tracking API's presentation map and
  the notifier's templates; `verify` checks all three.
- **H4 Projections are rebuildable.** Every derived item type is registered in
  `projections/registry.yaml` with a handler and a `rebuild` function. `gridctl rebuild <name>`
  recomputes it from source items. `verify` fails on an unregistered derived entity.
- **H5 Event time rules.** A parcel's state reflects the event with the greatest `occurred_at`,
  not the latest to arrive. History is append-only.

`gridctl` subcommands at the base: `deploy`, `verify`, `rebuild`, `show-parcel`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | A Kinesis-triggered Lambda that raises gets the whole batch again and holds up its shard until it succeeds or the records expire | Reproduce with a retry loop in the mapping configuration and assert on iterator behavior in the probe |
| P2 | Partial batch responses need `ReportBatchItemFailures` on the mapping and a `batchItemFailures` return value | None |
| P3 | DynamoDB stream records for TTL deletions are `REMOVE` events with a service principal in `userIdentity` | Have the janitor tool that performs expiry tag its deletes, and treat that tag the same way |
| P4 | SNS filter policies match message attributes unless the subscription's scope is the message body; without raw delivery the SQS body is an SNS envelope | None |
| P5 | A `Query` returns at most 1 MB per page; `Limit` is applied before a filter expression | None |
| P6 | Items lacking the index key attributes are absent from a GSI | None |
| P7 | A new stream mapping at `LATEST` sees nothing written before it was created | None |
| P8 | SQS message delay is at most 900 seconds | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| PRC-01 | debug | Parcels go backwards on the tracking page | base |
| PRC-02 | feature | Delivery exceptions | PRC-01 |
| PRC-03 | incident | One bad scan stalls a depot | PRC-01, PRC-02 |
| PRC-04 | change | Envelope v2 from new scanner firmware | PRC-02, PRC-03 |
| PRC-05 | feature | Route board | PRC-02, PRC-04 |
| PRC-06 | debug | Notifications go to the wrong subscribers | PRC-02, PRC-04 |
| PRC-07 | removal | Retire the legacy status attribute and poll endpoint | PRC-04, PRC-05, PRC-06 |
| PRC-08 | incident | Route board wrong after rollout to a new depot | all |

Ticket specifications are in `tickets/`, one file per ticket.
