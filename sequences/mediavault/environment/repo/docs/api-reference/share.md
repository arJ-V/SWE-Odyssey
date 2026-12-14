# ShareAPI

Function `mv-shares` (`services/shares/`), component `deploy/components/shares.py` (`ROUTES`).
Narrative: docs/runbooks/shares.md, "Partner routes". The owner's routes that create and revoke
shares are on the PortalAPI ([portal.md](portal.md)).

The caller is a partner without an account: it presents the share's token in the path and sends no
tenant header. The table holds the token's SHA-256, never the token (`common/shares.py`), and no answer
names the tenant.

| Route | Handler (`services/shares/partner_routes.py`) | Success | Does |
|---|---|---|---|
| `GET /s/{token}` | `show` | `200` | What the share offers now: the asset's public summary and state, the label, when the share ends, and a link per offered file |
| `GET /s/{token}/{kind}` | `fetch` | `302` | Redirects to the delivery link of that file (`Location`); delivery's own error answers are passed on with delivery's status |

Every request reads the share and the asset's record (ADR 0026): a share of an asset that is no
longer shown answers `404` like a token that never existed, and works again when the asset is shown
again. A share that names no kinds offers every rendition kind the asset has when the link is used;
the original only when named (`services/shares/rules.py` `offered_files`).

## Codes

| Status | Code | When |
|---|---|---|
| 404 | `not_found` | No share with this token, or its asset is not shown |
| 404 | `not_shared` | The share does not offer this kind |
| 404 | `no_route` | Invoked for another route |
| 410 | `expired`, `revoked` | The share has ended |
| 502 | `origin_unavailable` | The delivery function could not be asked; try again |
| any | delivery's codes | `GET /s/{token}/{kind}` passes on delivery's answer (`not_ready`, `rendition_not_found`, `gone`, `unknown_kind`) |

Each use of a file link is counted on the share (`uses`, `last_used_at`), which the owner sees in
`GET /assets/{id}/shares`.
