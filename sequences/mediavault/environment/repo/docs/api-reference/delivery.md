# DeliveryAPI

Function `mv-deliver` (`services/deliver/handler.py`), component `deploy/components/delivery_api.py`.
Narrative: docs/api.md, "DeliveryAPI". Every request carries `X-Tenant-Id`.

| Route | Handler | Success | Does |
|---|---|---|---|
| `GET /assets/{id}/renditions/{kind}` | `handler` → `link` | `200` | A presigned GET for one file of an asset: `{"asset_id", "kind", "url", "content_type", "expires_in"}` |

`kind` `poster` is answered by `poster` (the poster frame the record's `poster` names, a location
`s3://<bucket>/<key>`, served as `image/jpeg`; `404 rendition_not_found` when the asset has none).
Otherwise `kind` is `original` or a rendition kind in service (a profile in `profiles/`, ADR 0001). The asset
must be in one of `DELIVERABLE` (`ready`, `partial`). The file is the one the record names (the
original's key, or the kind's `catalog_field`), in the bucket the profile names; the content type is
the profile's (the record's own for the original). The link is signed with the shared SigV4 client
and is valid for `LINK_TTL_SEC` (`common/config.py`).

## Codes

| Status | Code | When |
|---|---|---|
| 401 | `tenant_required` | No `X-Tenant-Id` (`common/http.py`) |
| 404 | `not_found` | No such asset for this tenant |
| 404 | `unknown_kind` | No profile declares the kind |
| 404 | `rendition_not_found` | The asset has no file of that kind |
| 404 | `no_route` | Invoked for another route |
| 409 | `not_ready` | The asset is not in a deliverable state |

## Who else calls it

The delivery function is the one place that turns an asset and a kind into a file. The edge
(`services/edge/origin.py`), share links (`services/shares/origin.py`) and exports
(`services/export/fetch.py`) invoke it as API Gateway would, with the tenant's header, and follow its
answer (ADR 0022). A change to what this route answers changes what they serve, export and keep; their
tests run against this handler.
