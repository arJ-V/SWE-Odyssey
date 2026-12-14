# APIs

Both APIs are REST APIs with one stage, `prod`. Requests and responses are JSON. Every request
carries the caller's tenant in the header `X-Tenant-Id`. Errors look like
`{"error": "<code>", "message": "<text>"}`.

Inside the environment a stage is reachable at
`$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/<path>`; `tools/_client.py` builds
that URL from the API's name.

## UploadAPI (function `mv-presign`)

### `POST /assets`

Registers an upload.

```json
{"filename": "clip.mov", "content_type": "video/quicktime", "size_bytes": 20000,
 "metadata": {"title": "Opening scene"}}
```

`filename` is the client's name for the file (1 to 255 characters, no `/`). `size_bytes` and
`metadata` (string to string) are optional, as is `drill` (docs/runbooks/drills.md). Answer, `201`:

```json
{"asset_id": "ast-...", "state": "uploaded",
 "upload": {"method": "PUT", "url": "<presigned URL>", "headers": {"Content-Type": "video/quicktime"},
            "expires_in": 900}}
```

The client PUTs the bytes to `upload.url` and sends exactly the headers in `upload.headers`. The
bytes start with the container header (`common/container.py`); an upload without one ends
`failed` with `failure_reason` `unsupported_container`.
Errors: `400` (`bad_filename`, `bad_content_type`, `bad_size`, `bad_metadata`), `401`
`tenant_required`, `404` `unknown_tenant`, `413` `too_large`.

### `POST /assets/{id}/multipart`

Switches a registered upload to a multipart upload. Body `{"parts": 3}`. Answer, `200`:

```json
{"asset_id": "ast-...", "upload_id": "...", "expires_in": 900,
 "parts": [{"part_number": 1, "url": "<presigned URL>"}, ...]}
```

The client PUTs each part to its URL (every part but the last at least 5 MB) and keeps the
`ETag` response header of each.

### `POST /assets/{id}/multipart/complete`

Body `{"upload_id": "...", "parts": [{"part_number": 1, "etag": "\"...\""}, ...]}`. Answer `200`
once the object is assembled; `409` `multipart_failed` otherwise.

### `GET /assets/{id}` and `GET /assets`

One asset, or `{"assets": [...]}` for the tenant, oldest first. An asset is shown as

```json
{"asset_id": "ast-...", "tenant_id": "t-aurora", "state": "ready", "version": 4,
 "original_name": "clip.mov", "content_type": "video/quicktime", "media_type": "video",
 "size_bytes": 20000, "duration_ms": 21000, "created_at": 1790000000,
 "renditions": ["preview", "thumb_small", "waveform"]}
```

`failure_reason` is present on a `failed` asset.

## DeliveryAPI (function `mv-deliver`)

### `GET /assets/{id}/renditions/{kind}`

A download link for one file of an asset. `kind` is `poster` (the poster frame named by the
record's `poster`, `image/jpeg`, `404 rendition_not_found` when there is none), a rendition kind (docs/renditions.md) or
`original`. Answer, `200`:

```json
{"asset_id": "ast-...", "kind": "preview", "url": "<presigned URL>", "content_type": "image/webp",
 "expires_in": 300}
```

The link is a plain GET: no credentials and no special headers. Errors: `404` `not_found`
(no such asset for this tenant), `404` `unknown_kind`, `404` `rendition_not_found` (the asset has
no file of that kind), `409` `not_ready`.
