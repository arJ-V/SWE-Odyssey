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
| `duration_ms` | N | Video and audio only |
| `sha256` | S | SHA-256 of the original's bytes, hex (ADR 0004) |
| `metadata` | M | The client's metadata, string to string |
| `<kind>_key` | S | Key of a rendition; the attribute name is the profile's `catalog_field` |
| `rendition_sizes` | M | Rendition kind to size in bytes |
| `rendition_bytes` | N | Sum of `rendition_sizes` when the asset last finished rendering |
| `failure_reason` | S | Why a `failed` asset failed (`unsupported_type`, `empty`, `too_large`, `render_failed`) |
| `created_at`, `probed_at`, `rendered_at`, `updated_at` | N | Epoch seconds |

`sha256` was filled in for the existing library by the integrity backfill; assets uploaded
since do not have it yet.

## Table `tenants`

Partition key `tenant_id`.

| Attribute | Type | Meaning |
|---|---|---|
| `tenant_id` | S | For example `t-aurora` |
| `name`, `plan` | S | Display name and plan |
| `quota_bytes` | N | Storage the tenant has bought |
| `used_bytes` | N | Storage the tenant uses, as of the last usage report |
| `created_at` | N | Epoch seconds |

## Objects

`mv-ingest` holds originals and `mv-renditions` holds renditions; `thumb_small` renditions are
still written to `mv-legacy-thumbs`. All three are versioned. Keys follow one grammar in every
bucket (ADR 0002).
