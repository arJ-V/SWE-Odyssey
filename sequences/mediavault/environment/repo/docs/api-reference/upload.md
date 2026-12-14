# UploadAPI

Function `mv-presign` (`services/presign/`), component `deploy/components/upload_api.py`. Narrative:
docs/api.md, "UploadAPI". Every request carries `X-Tenant-Id`.

| Route | Handler (`services/presign/handler.py`) | Success | Does |
|---|---|---|---|
| `POST /assets` | `create_asset` | `201` | Registers an upload: creates the asset in `uploaded` and answers a presigned PUT (`upload.url`, `upload.headers`, `expires_in`) |
| `POST /assets/{id}/multipart` | `start_multipart` | `200` | Switches a registered upload to a multipart upload of `parts` parts; answers a presigned URL per part |
| `POST /assets/{id}/multipart/complete` | `complete_multipart` | `200` | Assembles the parts from their `part_number` and `etag` (`services/presign/multipart.py`) |
| `GET /assets` | `list_assets` | `200` | `{"assets": [...]}`: the tenant's assets, oldest first, in the view of `common/views.py` |
| `GET /assets/{id}` | `get_asset` | `200` | One asset in the same view |

## Request rules

Checked in `services/presign/validation.py` before anything is stored:

- `filename`: 1 to 255 characters, not blank, no `/`.
- `content_type`: a media type (`type/subtype`). Whether the pipeline renders that type is the
  probe's decision, not this check's.
- `size_bytes` (optional): a positive whole number, at most `MAX_ASSET_BYTES` (64 MiB).
- `metadata` (optional): an object of strings to strings.
- `drill` (optional): `mv-*` tag names to strings (docs/runbooks/drills.md); single-part uploads only.
- Completion: `upload_id` and a non-empty list of parts, each with `part_number` and `etag`.
- `parts` (multipart): 1 to `MAX_PARTS` (100).

The bytes start with the container header (`common/container.py`); the probe decides what is
acceptable once they arrive, and records why an upload was refused in `failure_reason`
(docs/data-model.md).

## Codes

| Status | Code | Raised in |
|---|---|---|
| 400 | `bad_filename`, `bad_content_type`, `bad_size`, `bad_metadata`, `bad_drill`, `bad_parts`, `bad_request` | `validation.py` |
| 401 | `tenant_required` | `common/http.py` |
| 404 | `unknown_tenant`, `not_found`, `no_route` | `handler.py` |
| 409 | `not_uploadable` (the asset is past `uploaded`) | `handler.py` |
| 409 | `multipart_failed` | `multipart.py` |
| 413 | `too_large` | `validation.py` |

ETags are handled here and nowhere else (ADR 0004): `multipart.py` and `validation.py` are the
server's side of the gate's `H4-content-identity` exception, `tools/upload.py` the client's.
