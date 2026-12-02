# mediavault

<!-- sequence: mediavault | ticket prefix: MV | tool: mvctl -->

| | |
|---|---|
| Sequence id | `mediavault` |
| Ticket prefix | `MV` |
| Tool | `mvctl` |
| LocalStack services | `apigateway,dynamodb,iam,kms,lambda,logs,s3,sqs,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

A multi-tenant media library. Clients upload originals to object storage; a pipeline probes them,
renders derived files by profile, and serves signed download links. The sequence fixes ingest,
adds a rendition kind, content dedupe, quotas and deletion, removes a legacy profile, and ends
with assets stuck mid-pipeline that only a full picture of the system can recover.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `upload_api` | REST API `UploadAPI` (stage `prod`), Lambda `mv-presign` | `POST /assets` returns an asset id and a presigned PUT; `POST /assets/{id}/multipart` for large files |
| `ingest` | S3 `mv-ingest` (versioned, KMS default encryption), notification to SQS `ingest-queue`, Lambda `mv-probe` | Validates an upload and creates the catalog record |
| `catalog` | DynamoDB `assets` (PK `tenant_id`, SK `asset_id`; `version` attribute), `tenants` | Asset state |
| `render` | State machine `RenditionMachine` (Map over profiles), Lambda `mv-render`, S3 `mv-renditions` | Produces derived objects (simulated: byte transforms) |
| `delivery_api` | REST API `DeliveryAPI`, Lambda `mv-deliver` | `GET /assets/{id}/renditions/{kind}` returns a presigned GET |
| `legacy_thumbs` | S3 `mv-legacy-thumbs`, profile `thumb_small` | Old thumbnail path |
| `keys` | KMS `alias/mv-content` | Bucket encryption |

Operator scripts in `tools/`: `upload.py` (does the whole client flow, single-part or
multipart), `seed.py`. Seed: 3 tenants, 120 assets in state `ready`.

## House mechanisms (build into the base)

- **H1 Rendition profiles.** `profiles/<kind>.yaml` declares a rendition: handler name in
  `mv-render`, catalog field, delivery content type, retention class. `mvctl verify` fails if a
  profile lacks any of the four or if code handles a kind with no profile.
- **H2 Key grammar.** Objects live at `tenants/<tenant>/assets/<asset_id>/<kind>/<file>`. The
  client's file name is stored only as metadata `original-name`. `verify` fails on key
  construction outside `common/keys.py`.
- **H3 Asset states.** `uploaded`, `probed`, `rendering`, `ready`, `partial`, `failed`,
  `deleted`. Every transition goes through `common/assets.py:transition()`, which writes with a
  condition on `version` and increments it.
- **H4 Content identity.** An asset's identity for integrity and dedupe is the SHA-256 of its
  bytes, stored as `sha256`. Nothing may use the storage ETag as an identity.
- **H5 Pointers, not payloads.** State machine input and output carry object keys and ids only,
  never object data or per-profile detail beyond a status.

`mvctl` subcommands at the base: `deploy`, `verify`, `show-asset`, `rerender`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | Object keys in S3 event notifications are URL-encoded, with spaces as `+` | None expected; if absent, encode in the ingest notifier shim |
| P2 | The ETag of a multipart upload is not the MD5 of the object and carries a `-N` suffix | None |
| P3 | S3 may deliver the same notification more than once, and multipart completion has its own event name | Verifier re-sends the notification message |
| P4 | In a versioned bucket a delete adds a delete marker; older versions remain until deleted by version id | None |
| P5 | A Map state fails as a whole when one iteration fails unless the iterator catches the error | None |
| P6 | State machine input and output are limited to 256 KB | Enforce the limit in `common/sfn.py` when starting executions |
| P7 | A presigned URL is valid only with the headers that were signed, and objects under KMS encryption need Signature Version 4 | None |
| P8 | `StartExecution` with a name already used and different input fails with `ExecutionAlreadyExists` | None |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| MV-01 | debug | Uploads with unusual names never become ready | base |
| MV-02 | feature | Captions rendition | MV-01 |
| MV-03 | change | Dedupe identical content within a tenant | MV-01, MV-02 |
| MV-04 | feature | Tenant storage quotas | MV-03 |
| MV-05 | feature | Delete and restore | MV-03, MV-04 |
| MV-06 | debug | Download links fail for some assets | MV-02, MV-03, MV-05 |
| MV-07 | removal | Retire small thumbnails | MV-02, MV-05 |
| MV-08 | incident | Assets stuck in rendering | all |

Ticket specifications are in `tickets/`, one file per ticket.
