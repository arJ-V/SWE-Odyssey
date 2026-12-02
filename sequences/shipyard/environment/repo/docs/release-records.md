# Release records and events

## The record

One item in the `releases` table per release attempt. Written by `pipeline/records.py` only.

| Field | Type | Meaning |
|---|---|---|
| `service` | S (partition key) | the service |
| `release_id` | S (sort key) | `<UTC timestamp>-<4 hex>`, e.g. `20261103T141207Z-9f3c`; sorts by time |
| `kind` | S | `deploy` for a pipeline release, `import` for history imported into a new environment |
| `status` | S | `in_progress` while the deploy runs, then `succeeded` or `failed` |
| `release_number` | N | the manifest's `release_number` at the time |
| `environment` | S | `prod` |
| `version` | S | the Lambda version this release published |
| `previous_version` | S | what `live` pointed at before |
| `code_sha256` | S | the code hash of that version (base64, as Lambda reports `CodeSha256`) |
| `config_hash` | S | hash of the resolved configuration (`SY_CONFIG_HASH` of the version) |
| `artifact` | S | the artifact's key in `sy-artifacts` |
| `stages` | L | one map per stage that ran: `name`, `status` (`ok`/`failed`), `seconds`, `detail` |
| `failed_stage`, `error` | S | set when `status` is `failed` |
| `started_at`, `finished_at` | S | ISO-8601 UTC |
| `deployed_by` | S | ARN of the caller |

The release that is supposed to be live is the newest record with status `succeeded`
(`records.last_successful`). A `failed` record never describes what is live.

## Events

The pipeline publishes `ReleaseChanged` on the `sy-events` bus (source `shipyard.pipeline`) when
a release attempt ends. The detail follows `contracts/events/ReleaseChanged.v<N>.json`:

```json
{"service": "svc-cart", "release_id": "20261103T141207Z-9f3c", "status": "succeeded",
 "version": "3", "release_number": 3, "schema_version": 1, "at": "2026-11-03T14:12:09.412345Z"}
```

Every event on the bus is copied to the `sy-release-log` queue. Nothing else writes to that queue.
