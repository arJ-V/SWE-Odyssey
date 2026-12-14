# Share links

A share lets someone without an account (a partner agency, a client, a broadcaster) download some
of one asset's files for a limited time. The asset's owner creates it in the portal and passes on
a link; whoever holds the link fetches files without a tenant header. It is the function
`mv-shares`, the table `shares` (common/shares.py), the REST API `ShareAPI` that partners call, and
three routes the component adds to the PortalAPI (deploy/components/shares.py).

## Rules

- **The token is the credential, and it is shown once.** `POST /assets/{id}/shares` answers the
  token and the link; nothing answers them again. The table keeps the SHA-256 of the token, never
  the token, so a copy of the table, a backup or a logged item opens nothing. An owner who lost a
  link revokes the share and makes a new one. Owners and operators name a share by its `share_id`.
- **A share does not copy the asset.** Whether the asset is shown, and which files it has, is read
  from the catalog every time the link is used. While the asset is deleted the link answers
  `404 not_found`, exactly as for a token that never existed; when the asset is restored before the
  share expires, the link works again. Nothing about the share changes in either case, and nothing
  here deletes a share when its asset is deleted. A purged asset leaves its shares answering 404
  until they expire.
- **Delivery decides the file.** A partner's file link is the delivery API's answer to the owner's
  own request for that file (services/shares/origin.py): same file, same content type, same link
  lifetime. A share never builds a link or names a bucket. Whatever delivery answers instead of a
  link (`409 not_ready` while the asset is being rendered, `404 rendition_not_found`, `410 gone` for
  a retired kind) is passed on as it is. A link handed out shortly before the share expires stays
  usable for delivery's link lifetime.
- **Kinds come from the registry.** A share made without `kinds` offers every rendition kind the
  asset has when the link is used: a kind added to `profiles/` later is offered, one taken out of
  service is not. The original is offered only when the owner names `original`. Named kinds must be
  `original` or declared in `profiles/` when the share is made.
- **Limits.** Lifetime 300 seconds to 10 days (default 3 days), fixed when the share is made; a
  share is not extended. At most 25 active shares per asset. A label of at most 200 characters.
- **Partners see the asset, not the tenant.** The partner's answers carry the file name, media and
  content type, size, duration and frame size of the asset, and its files. Never the tenant, other
  assets, keys or buckets.

## Owner routes (PortalAPI)

These keep the portal's conventions (docs/portal-api.md): `X-Tenant-Id`, `404 not_found` for an asset
the portal does not show, `Cache-Control: private, no-store`.

### `POST /assets/{id}/shares`

```json
{"expires_in": 86400, "kinds": ["preview", "original"], "label": "for the agency"}
```

Every field is optional. Answer, `201`:

```json
{"share_id": "shr-...", "asset_id": "ast-...", "kinds": ["preview", "original"], "label": "for the agency",
 "status": "active", "created_at": 1780272000, "created": "2026-06-01T00:00:00Z",
 "expires_at": 1780358400, "expires": "2026-06-02T00:00:00Z", "uses": 0,
 "token": "<token>", "url": "<ShareAPI stage>/s/<token>"}
```

### `GET /assets/{id}/shares`

`{"asset_id": ..., "shares": [...]}`, oldest first, each as above without `token` and `url`, with
`status` `active`, `expired` or `revoked`, and `revoked_at`/`revoked`, `last_used_at`/`last_used`
when they apply. `uses` counts the file links handed out. Expired shares are listed until the
table's TTL removes them.

### `DELETE /assets/{id}/shares/{share}`

Revokes the share named by its `share_id`; answers the share. Revoking it again answers the same.

## Partner routes (ShareAPI)

No tenant header; every answer is `Cache-Control: no-store` with `Referrer-Policy: no-referrer`.

### `GET /s/{token}`

```json
{"asset": {"original_name": "harbour.mov", "media_type": "video", "content_type": "video/mp4",
           "size_bytes": 20016, "duration_ms": 30000},
 "state": "ready", "label": "for the agency", "expires_at": 1780358400, "expires": "2026-06-02T00:00:00Z",
 "files": [{"kind": "preview", "content_type": "image/webp", "href": "<ShareAPI stage>/s/<token>/preview"}]}
```

`files` lists each offered kind for which the asset's record names a file, read from the record and
the profiles as the portal reads them.

### `GET /s/{token}/{kind}`

`302` with `Location` set to the download link; the body carries it too:
`{"kind": "preview", "url": "...", "content_type": "image/webp", "expires_in": 300}`.

## Errors

| Status | Code | When |
|---|---|---|
| 400 | `bad_request` | A body that is not JSON or has other fields; `expires_in`, `kinds` or `label` out of bounds |
| 400 | `unknown_kind` | `kinds` names a kind no profile declares |
| 401 | `tenant_required` | An owner route without `X-Tenant-Id` |
| 404 | `unknown_tenant` | An owner route for a tenant that does not exist |
| 404 | `not_found` | Owner: no such asset, or one the portal does not show. Partner: no share with this token, or its asset is not shown |
| 404 | `share_not_found` | `DELETE` of a share id the asset does not have |
| 404 | `not_shared` | The share does not offer this kind |
| 409 | `too_many_shares` | The asset already has the maximum of active shares |
| 410 | `expired`, `revoked` | The share has ended |
| 502 | `origin_unavailable` | The delivery function could not be asked; try again |
| 500 | `internal` | A fault of ours; the message carries the request id to look for in the function's log |

Delivery's own codes (`not_ready`, `rendition_not_found`, `gone`, `unknown_kind`) pass through on
`GET /s/{token}/{kind}` with delivery's status.

## Operating it

- A partner reports a dead link: ask the owner for the `share_id` and read the share with
  `GET /assets/{id}/shares`. `expired` and `revoked` are the share; `404 not_found` on a share that is
  `active` means the asset is not shown (deleted) or gone; a delivery code is the asset's state.
- A link was sent to the wrong person: the owner revokes it (`DELETE`); it stops at once.
- Nothing here changes stored data of other components, and the table holds no customer files.
  Deploying the component again never changes a share.
