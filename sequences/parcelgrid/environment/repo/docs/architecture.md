# Architecture

## The flow of a scan

1. A scanner puts an **event** on the Kinesis stream `scan-events` (two shards). Scanners use the
   parcel id as partition key. An event is an envelope (`adr/0002-event-envelope.md`):

   ```json
   {"v": 1, "type": "in_transit", "parcel_id": "PG-000123", "occurred_at": "2025-03-10T09:41:07Z",
    "source": "hub-ham-h1", "payload": {"seq": 4411, "facility": "HAM-H1"}}
   ```

   `type` is the status the event reports. `occurred_at` is when it happened at the scanner, which
   can be long before it reaches us: handhelds and some depots upload in batches.
   `payload.seq` is the scanner's own counter.

2. **pg-enricher** reads the stream. It validates the envelope, checks the transition against the
   status graph (`adr/0003-status-graph.md`), appends the event to the parcel's history and
   updates the parcel's state. What it will not store goes to `quarantine-queue`
   (`runbooks/quarantine.md`).

3. History and state live in the single table `parcelgrid` (`keys.md`, `adr/0001-single-table.md`).

4. **pg-projector** follows the table's stream. When a parcel's state is written it publishes a
   **status message** to the SNS topic `parcel-status`, and it keeps the projections current
   (`adr/0004-projections.md`). Items that were bulk-loaded are not projected one by one
   (`runbooks/bulk-load.md`).

5. The topic fans out to queues (`adr/0007-status-fan-out.md`, `config/subscriptions.yaml`):
   `notify-queue` feeds **pg-notifier**, which writes customer notices; `billing-queue` feeds
   **pg-billing**, which raises the delivery charge.

6. **pg-tracking** answers the tracking API from the table.

## The status message

A status message is an envelope of type `status`, published by `common/publisher.py`:

```json
{"v": 1, "type": "status", "parcel_id": "PG-000123", "occurred_at": "2025-03-10T09:41:07Z",
 "source": "parcelgrid",
 "payload": {"event": "delivered", "status": "delivered", "legacy_status": "DLVD",
             "route_id": "RT-102", "detail": {"signed_by": "M. Brandt"}}}
```

`payload.event` says what happened to the parcel and `payload.status` is the parcel's status
afterwards; `occurred_at` is the event time of the scan behind it.

## Functions

| Function | Trigger | Writes |
|---|---|---|
| pg-enricher | `scan-events` (Kinesis mapping) | ParcelEvent, ParcelState; `quarantine-queue` |
| pg-projector | table stream (DynamoDB mapping) | derived entities; `parcel-status` |
| pg-rebuilder | `gridctl rebuild`, the `seed` component | derived entities, backfills |
| pg-notifier | `notify-queue` | Notice |
| pg-billing | `billing-queue` | Charge |
| pg-tracking | REST API `TrackingAPI` | nothing |
| pg-janitor | `tools/expire.py` | deletes expired ParcelState items |
| pg-seeder | the `seed` component, `tools/seed.py` | bulk loads |

Each function has a `service.yaml` beside its handler that says what it consumes, which envelope
versions it accepts and what it produces, and a role `<function>-role` whose policy is
`iam/<function>.json`. Roles document what a function is meant to touch.

## The tracking API

REST API `TrackingAPI`, stage `prod`, Lambda proxy integration to pg-tracking.

| Route | Answer |
|---|---|
| `GET /parcels/{id}` | status, label, route, facilities passed, and the history |
| `GET /parcels/{id}/poll` | the compact answer of the old shipper integration (`st` is the legacy status code) |

Unknown parcels answer 404. Releasing a route change is described in `runbooks/api-release.md`.

## Environments

There is one environment. Its parameters are in `config/params.yaml`; durations there are short
so that waiting for them is practical (production values are noted beside them).
