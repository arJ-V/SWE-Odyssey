# Data model

## Table `assets`

Partition key `tenant_id`, sort key `asset_id`. The index `by-asset` (partition key `asset_id`)
lets operator tools find an asset without knowing its tenant. One item per asset:

| Attribute | Type | Meaning |
|---|---|---|
| `tenant_id`, `asset_id` | S | Identity. Asset ids look like `ast-<20 hex digits>` |
| `state` | S | `uploaded`, `probed`, `rendering`, `ready`, `partial`, `failed` or `deleted` (ADR 0003) |
| `version` | N | Starts at 1, plus one for every state change |
| `original_name` | S | The file name the client gave |
| `original_key` | S | Key of the original in `mv-ingest` |
| `content_type`, `media_type` | S | As stored, and its major type (`video`, `image`, `audio`) |
| `declared_size` | N | `size_bytes` of the upload request, when the client sent one |
| `size_bytes` | N | Size of the original, measured by the probe |
| `duration_ms` | N | Video and audio only, from the original's container header |
| `frame_width`, `frame_height` | N | Video and image only, from the container header |
| `sha256` | S | SHA-256 of the original's bytes, hex (ADR 0004) |
| `metadata` | M | The client's metadata, string to string |
| `poster` | S | A poster frame the client chose for the asset, as a location `s3://<bucket>/<key>` (served as kind `poster`, ADR 0002's grammar does not apply to it); absent when the asset has none |
| `<kind>_key` | S | Key of a rendition; the attribute name is the profile's `catalog_field` |
| `rendition_sizes` | M | Rendition kind to size in bytes |
| `rendition_bytes` | N | Sum of `rendition_sizes` when the asset last finished rendering |
| `failure_reason` | S | Why a `failed` asset failed (`unsupported_type`, `unsupported_container`, `empty`, `too_large`, `render_failed`) |
| `created_at`, `probed_at`, `rendered_at`, `updated_at` | N | Epoch seconds |

## Table `tenants`

Partition key `tenant_id`. Account management maintains tenants in the tenant console.

| Attribute | Type | Meaning |
|---|---|---|
| `tenant_id` | S | For example `t-aurora` |
| `name`, `plan` | S | Display name and plan |
| `quota_bytes` | N | Storage the tenant has bought |
| `used_bytes` | N | Storage the tenant uses, as of the last usage report |
| `contract` | M | What was agreed with the customer beyond its plan: `signed` (a date) and `clauses`, clause name to the agreed wording, free text (ADR 0009) |
| `kms_alias` | S | The tenant's own KMS key, when it brought one (ADR 0010) |
| `watermark` | M | `{"bucket": ..., "key": ...}`: the image stamped into the tenant's previews, when it has one |
| `created_at` | N | Epoch seconds |

## Table `ops_applied`

Partition key `number`. One item per release step that has run in this environment (ADR 0011):
`number` (`"0012"`), `name`, `description`, `applied_at` (epoch seconds), `seconds` and `summary`
(what the step reported, JSON text). `bin/mvctl ops list` prints it.

## Objects

`mv-ingest` holds originals and `mv-renditions` holds renditions; `thumb_small` renditions are
written to `mv-legacy-thumbs`. All three are versioned. Keys follow one grammar in every bucket
(ADR 0002). Objects of a tenant with its own key are encrypted with that key (ADR 0010).

## Tables of the features around the pipeline

Each table has one module in `common/` that writes it (ADR 0003: writes to tables belong in
`common/`), and that module's docstring is the full description of its items. None of them is a
second catalog: what they hold about an asset is derived from its record or points at it (ADR 0026).

| Table | Keys | TTL attribute, index | Written by | Holds |
|---|---|---|---|---|
| `audit` | `subject` (`tenant:<id>`), `entry` (time-ordered) | index `by-operator` | `common/audit.py` | One entry per console change: operator, reason, time, each changed attribute before and after (ADR 0015) |
| `search_index` | `tenant_id`, `entry` (`doc#<asset_id>`) | | `common/search_index.py` | One search document per shown asset: the fields a result shows and its weighted terms (ADR 0016) |
| `edge_cache` | `scope`, `entry` | `expires_at`; index `by-kind` | `common/edge_cache.py` | Delivery answers kept briefly, fill markers and purge fences (ADR 0017) |
| `shares` | `token_hash` (SHA-256 of the token) | `expires_at`; index `by-asset` (`subject`, `created_at`) | `common/shares.py` | One item per share link: the asset, the kinds offered, its lifetime and uses; never the token |
| `webhooks` | `tenant_id`, `entry` (`endpoint#`, `event#`, `asset#`, `delivery#`) | `expires_at` | `common/webhook_store.py` | Endpoints (secrets sealed with the content key), events, what was announced per asset and record version, delivery attempts (ADR 0019) |
| `analysis` | `tenant_id`, `asset_id` | | `common/analysis_store.py` | One analysis per asset: results, settings, the analyzer version and a fingerprint of the original read |

The usage report adds one attribute to a tenant record besides `used_bytes`: `usage_reported_at`
(epoch seconds), the time of the report that wrote it (`common/usage_report.py`, ADR 0020).

## Buckets of the features around the pipeline

| Bucket | Versioned | Encryption | Holds | Written by |
|---|---|---|---|---|
| `mv-branding` | yes | bucket default | Images the tenant console stores for tenants' previews, named by their SHA-256 | `services/admin/branding.py` |
| `mv-exports` | no | per object: the tenant's own key, or the bucket default | Exports under `exports/<tenant>/<export_id>/`: manifest, parts, files; expire after `KEEP_DAYS` (`deploy/components/export.py`) | `services/export/store.py` |
| `mv-reports` | yes | the content key | Usage reports and daily and monthly billing files (`services/billing/reports.py` names them) | `services/billing/` |

Names in `mv-branding` and `mv-reports` are made in the one module named for each; they are not
asset keys (ADR 0002). Inside an export, each file's path is the file's key in the grammar of
ADR 0002 under the export's prefix (docs/runbooks/export.md, "The layout").
