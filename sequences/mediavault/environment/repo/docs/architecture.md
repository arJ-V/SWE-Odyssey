# Architecture

```
client ── POST /assets ─────────────► UploadAPI ──► mv-presign ──► assets (uploaded)
client ── PUT bytes (presigned) ────► S3 mv-ingest
                                          │ object event
                                          ▼
                                      mv-notify ──► SQS ingest-queue ──► mv-probe ──► assets (probed → rendering)
                                                         │ 3 failed attempts              │ StartExecution
                                                         ▼                                ▼
                                                    ingest-dlq                    RenditionMachine
                                                                                   Map over profiles ──► mv-render ──► S3 mv-renditions
                                                                                   Finalize ──────────► mv-render ──► assets (ready)
client ── GET /assets/{id}/renditions/{kind} ► DeliveryAPI ──► mv-deliver ──► presigned GET
```

## Components

| Component (`deploy/components/`) | Resources | What it does |
|---|---|---|
| `keys` | KMS `alias/mv-content` | The content key |
| `catalog` | DynamoDB `assets`, `tenants` | Asset records and tenants |
| `storage` | S3 `mv-ingest` (versioned, encrypted with the content key), `mv-renditions` (versioned) | Originals and renditions |
| `legacy_thumbs` | S3 `mv-legacy-thumbs`, SQS `legacy-thumbs-events` | The first release's thumbnail store, still used by `thumb_small` |
| `seed` | Lambda `mv-seed` | Loads the seed library into a new environment |
| `render` | Lambda `mv-render`, state machine `RenditionMachine` | Writes renditions |
| `ingest` | SQS `ingest-queue`, `ingest-dlq`, Lambda `mv-probe`, Lambda `mv-notify` | Turns uploads into assets |
| `upload_api` | REST API `UploadAPI`, Lambda `mv-presign` | Registers uploads, lists assets |
| `delivery_api` | REST API `DeliveryAPI`, Lambda `mv-deliver` | Download links |
| `ops` | Lambda `mv-ops` | Operator actions behind `mvctl` |

## The life of an upload

1. The client registers the upload (`POST /assets`). `mv-presign` creates the asset in state
   `uploaded` and answers with a presigned PUT for the ingest bucket. Large files switch to a
   multipart upload through the two multipart routes.
2. The ingest bucket announces the new object. `mv-notify` forwards the storage event to
   `ingest-queue` (ADR 0007).
3. `mv-probe` consumes the queue. It inspects the object (size, content type, a simulated
   duration), records the findings and moves the asset to `probed`, or to `failed` when the
   upload is not acceptable. It then starts `RenditionMachine` for the profiles that apply to
   the asset's media type and moves the asset to `rendering`.
4. The machine runs one `mv-render` task per profile. Each task reads the original, writes the
   rendition object and records its key on the asset. A last task moves the asset to `ready`.
   When rendering fails the asset becomes `failed`.
5. `mv-deliver` answers link requests for assets that are `ready` or `partial`.

Events and queue messages are delivered at least once, and steps can be retried. Asset state is
therefore changed only through one function that refuses a move when the asset is not where
the caller thought it was (ADR 0003).

## Rendering capacity

`mv-render` runs at most two copies at a time (reserved concurrency). The machine retries a
throttled task (and a task the Lambda service could not run) with a capped, jittered backoff,
so a burst of uploads queues inside Step Functions instead of failing.

## Tenancy

Every API request names its tenant in the `X-Tenant-Id` header; a tenant sees only its own
assets. Keys in both buckets start with the tenant (ADR 0002), and catalog items are keyed by
tenant first. Tenants carry `quota_bytes` and `used_bytes`; usage is brought up to date by the
nightly usage report (docs/runbooks/usage-report.md).
