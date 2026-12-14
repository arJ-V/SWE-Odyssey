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
| `keys` | KMS `alias/mv-content` | The content key (tenants' own keys: ADR 0010) |
| `catalog` | DynamoDB `assets`, `tenants`, `ops_applied` | Asset records, tenants, the release steps run here |
| `storage` | S3 `mv-ingest` (versioned, encrypted with the content key), `mv-renditions` (versioned) | Originals and renditions |
| `legacy_thumbs` | S3 `mv-legacy-thumbs`, SQS `legacy-thumbs-events` | Small thumbnails (`thumb_small`) |
| `render` | Lambda `mv-render`, state machine `RenditionMachine` | Writes renditions |
| `ingest` | SQS `ingest-queue`, `ingest-dlq`, Lambda `mv-probe`, Lambda `mv-notify` | Turns uploads into assets |
| `upload_api` | REST API `UploadAPI`, Lambda `mv-presign` | Registers uploads, lists assets |
| `delivery_api` | REST API `DeliveryAPI`, Lambda `mv-deliver` | Download links |
| `ops` | Lambda `mv-ops` | Operator actions behind `mvctl` |
| `release` | Lambda `mv-release` | Runs the release steps in `deploy/releases/` (ADR 0011); deploys last |

## The life of an upload

1. The client registers the upload (`POST /assets`). `mv-presign` creates the asset in state
   `uploaded` and answers with a presigned PUT for the ingest bucket. Large files switch to a
   multipart upload through the two multipart routes.
2. The ingest bucket announces the new object. `mv-notify` forwards the storage event to
   `ingest-queue` (ADR 0007).
3. `mv-probe` consumes the queue. It inspects the object (size, content type, and the container
   header every original starts with: media type, duration, frame size; `common/container.py`),
   records the findings and moves the asset to `probed`, or to `failed` when the
   upload is not acceptable. It then starts `RenditionMachine` for the profiles that apply to
   the asset's media type and moves the asset to `rendering`.
4. The machine runs one `mv-render` task per profile. Each task reads the original, writes the
   rendition object (under the tenant's own key when it has one, ADR 0010) and records its key
   on the asset. A last task moves the asset to `ready`.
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

A tenant record also carries what was agreed with that customer: its contract (ADR 0009), its
own encryption key if it brought one (ADR 0010) and the watermark stamped into its previews.
Account management maintains them in the tenant console; `mvctl tenants show <id>` prints them.

## Around the pipeline

The pipeline above turns uploads into assets. Around it sit the features customers and operators
use every day. None of them changes an asset's state, and none of them keeps a copy of a record it
acts on (ADR 0026): they read the catalog, or follow its changes.

```
assets ── stream (keys only) ──┬──► mv-indexer ──► search_index ◄── GET /search (PortalAPI)
                               ├──► mv-edge ─────► edge_cache   ◄── EdgeAPI ──► mv-deliver
                               └──► mv-webhooks ─► webhooks ──► SQS webhook-deliveries ──► customers' endpoints
                                                                     │ 8 failed attempts
                                                                     ▼
                                                                webhook-dlq
PortalAPI ── mv-portal (catalog reads) · mv-shares · mv-webhooks · mv-analyze · mv-indexer
ShareAPI ─── mv-shares ──► mv-deliver ──► link                (partners, by token)
mv-export ── ExportMachine ──► mv-deliver ──► mv-exports      (operators, per tenant)
mv-billing ─ usage report and billing files ──► mv-reports    (operators, nightly)
AdminAPI ─── mv-admin ──► tenants, audit, mv-branding         (account management)
```

| Component (`deploy/components/`) | Resources | What it does |
|---|---|---|
| `edge` | REST API `EdgeAPI`, Lambda `mv-edge`, DynamoDB `edge_cache` | Keeps delivery's answers briefly, purged by every change of the record (ADR 0017) |
| `admin_api` | REST API `AdminAPI`, Lambda `mv-admin`, DynamoDB `audit`, S3 `mv-branding` | The tenant console: tenants, contracts, keys, watermarks, with an audit trail (ADR 0015) |
| `analyze` | Lambda `mv-analyze`, DynamoDB `analysis` | Scenes and loudness of an original, on request (docs/runbooks/analysis.md) |
| `indexer` | Lambda `mv-indexer`, DynamoDB `search_index` | Search documents derived from the catalog (ADR 0016) |
| `shares` | REST API `ShareAPI`, Lambda `mv-shares`, DynamoDB `shares` | Time-limited links for partners (docs/runbooks/shares.md) |
| `webhooks` | Lambda `mv-webhooks`, DynamoDB `webhooks`, SQS `webhook-deliveries`, `webhook-dlq` | Signed events to tenants' endpoints (ADR 0019) |
| `portal_api` | REST API `PortalAPI`, Lambda `mv-portal` | The customer portal's API, and the routes other components add to it (ADR 0021) |
| `export` | Lambda `mv-export`, state machine `ExportMachine`, S3 `mv-exports` | A tenant's records and files, with a manifest (ADR 0018) |
| `billing` | Lambda `mv-billing`, S3 `mv-reports` | The usage report and billing files (ADR 0020) |

`deploy/components/_assets_stream.py` is not a component: the components whose functions follow the
catalog call it to enable the `assets` stream and attach their consumer.

### Following the catalog

The `assets` table's stream carries keys only. Each consumer reads the records of a batch itself,
per tenant, and decides from the record as it is now, so a change that arrives twice, late or out of
order leads to the same result (`common/asset_changes.py`). Consumers stay batch-shaped: a release
step that changes every record of the library produces a burst of changes, and a consumer that did
work per change would compete with the step for the same tables. A fourth consumer is not added
(docs/runbooks/capacity.md).

### Files leave through delivery

The edge, share links and exports get files by asking `mv-deliver` as the asset's owner would and
following its link (ADR 0022). Their roles have no grant on the content buckets. Whatever delivery
decides about a file (whether it may be served, which object a kind means, its content type) holds
for them without a change.

The routes of every API (the PortalAPI's served by several functions, ADR 0021), with the code behind
each, are in `docs/api-reference/`.
