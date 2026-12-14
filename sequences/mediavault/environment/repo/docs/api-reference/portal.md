# PortalAPI

One API, several functions (ADR 0021). The portal's own routes are `ROUTES` in
`deploy/components/portal_api.py` on `mv-portal`; other components add theirs with `PORTAL_ROUTES`.
Every request carries `X-Tenant-Id`; every answer follows docs/portal-api.md, "Conventions" (errors,
times, paging, `404` for what is not shown). The stage's revision is
`<portal REVISION>+<component>.<PORTAL_REVISION>...`.

## The portal's routes (`mv-portal`, `services/portal/`)

Narrative: docs/portal-api.md, "Routes".

| Route | Handler | Success | Does |
|---|---|---|---|
| `GET /assets` | `browse_routes.browse` | `200` | Browse: filters (state, media, created range, updated since, name, `has` kinds), sorts, keyset cursor, facets |
| `GET /activity` | `browse_routes.activity` | `200` | What changed lately, newest first |
| `GET /assets/{id}` | `asset_routes.show` | `200` | One asset in full, with its file entries |
| `GET /assets/{id}/status` | `asset_routes.status` | `200` | Where an upload is; the kinds still pending while it renders |
| `GET /assets/{id}/renditions` | `rendition_routes.listing` | `200` | The asset's files: the original and one entry per kind in service whose catalog field is set |
| `GET /assets/{id}/renditions/{kind}` | `rendition_routes.one` | `200` | One of them, with its DeliveryAPI route |
| `POST /assets/lookup` | `lookup_routes.lookup` | `200` | Summaries of up to 100 assets by id, in the order asked; the rest under `not_found` |
| `GET /tenant` | `account_routes.tenant` | `200` | The tenant's name, plan and quota |
| `GET /usage` | `account_routes.usage_page` | `200` | Storage used against the quota, with the basis of the figure, and the library in counts |
| `GET /kinds` | `account_routes.kinds` | `200` | The rendition kinds in service, and the retired ones |

Which files an asset has is decided in one place, `services/portal/files.py`; which assets are shown
in `services/portal/visibility.py`; which kinds exist in `services/portal/registry.py`, from
`profiles/` (ADR 0001).

Codes: `bad_query`, `bad_cursor`, `bad_request` (400); `tenant_required` (401); `unknown_tenant`,
`not_found`, `unknown_kind`, `rendition_not_found`, `no_route` (404); `gone` (410, a retired kind);
`internal` (500).

## Search (`mv-indexer`, component `indexer`)

Narrative: docs/runbooks/search.md, "The route"; ADR 0016.

| Route | Handler | Success | Does |
|---|---|---|---|
| `GET /search` | `services/indexer/query.py` `answer` | `200` | Assets whose name or metadata hold every word of `q` (the last as a prefix), filtered by media, state and `has` kinds; `complete` says whether every document was read |

Codes: `bad_query`, `bad_cursor`, `unknown_kind` (400); `tenant_required` (401); `no_route` (404).

## Share links, owner side (`mv-shares`, component `shares`)

Narrative: docs/runbooks/shares.md, "Owner routes". The partner side is the ShareAPI ([share.md](share.md)).

| Route | Handler (`services/shares/owner_routes.py`) | Success | Does |
|---|---|---|---|
| `POST /assets/{id}/shares` | `create` | `201` | A share of the asset: lifetime, kinds offered, label. The token is in this answer and nowhere else |
| `GET /assets/{id}/shares` | `listing` | `200` | The asset's shares, without tokens |
| `DELETE /assets/{id}/shares/{share}` | `revoke` | `200` | Ends a share at once |

Codes: `bad_request`, `unknown_kind` (400); `tenant_required` (401); `unknown_tenant`, `not_found`,
`share_not_found`, `no_route` (404); `too_many_shares` (409).

## Webhooks (`mv-webhooks`, component `webhooks`)

Narrative: docs/runbooks/webhooks.md, "The routes"; ADR 0019.

| Route | Handler (`services/webhooks/routes.py`) | Success | Does |
|---|---|---|---|
| `POST /webhooks` | `create` | `201` | Registers an endpoint (`url`, `events`, `description`); the signing secret is answered here once |
| `GET /webhooks` | `listing` | `200` | The tenant's endpoints |
| `GET /webhooks/events` | `event_listing` | `200` | The tenant's events, newest first, or one asset's (`?asset_id=`), oldest first |
| `GET /webhooks/{id}` | `show` | `200` | One endpoint, with its status and failure count |
| `PATCH /webhooks/{id}` | `change` | `200` | Changes `url`, `events`, `description` or `enabled` |
| `DELETE /webhooks/{id}` | `remove` | `200` | Removes the endpoint; its queued deliveries are dropped when they come up |
| `POST /webhooks/{id}/secret` | `rotate` | `200` | A new secret; the previous one signs beside it for a day |
| `POST /webhooks/{id}/test` | `test` | `200` | Sends a `webhook.test` event now and answers what the endpoint said |
| `GET /webhooks/{id}/deliveries` | `deliveries` | `200` | The endpoint's delivery attempts, newest first |

Codes: `bad_url`, `bad_events`, `bad_request`, `bad_cursor` (400); `tenant_required` (401);
`unknown_tenant`, `endpoint_not_found`, `no_route` (404); `too_many_endpoints`, `changed` (409).

## Analysis (`mv-analyze`, component `analyze`)

Narrative: docs/runbooks/analysis.md, "The routes".

| Route | Handler (`services/analyze/routes.py`) | Success | Does |
|---|---|---|---|
| `POST /assets/{id}/analysis` | `analyse` | `200` | Analyses the asset's original now (scenes, loudness, as its media type allows) and keeps the result |
| `GET /assets/{id}/analysis` | `show` | `200` | The kept analysis, marked `current` or `stale` |

Codes: `bad_request` (400); `tenant_required` (401); `unknown_tenant`, `not_found`, `not_analyzed`,
`no_route` (404); `not_ready`, `not_applicable` (409), and the original's own problems, which
docs/runbooks/analysis.md lists with their statuses.

