# EdgeAPI

Function `mv-edge` (`services/edge/`), component `deploy/components/edge.py`. Narrative:
docs/runbooks/edge-cache.md; ADR 0017. Every request carries `X-Tenant-Id`.

| Route | Handler | Success | Does |
|---|---|---|---|
| `GET /assets/{id}/renditions/{kind}` | `services/edge/serve.py` `answer` | delivery's | The DeliveryAPI's answer for the same request, from the edge's store when it has a current one |

The route, its answers and its errors are the DeliveryAPI's ([delivery.md](delivery.md)): on a miss
the edge invokes `mv-deliver` (`services/edge/origin.py`) and passes its answer on. What it adds:

| Header | Meaning |
|---|---|
| `X-Cache: Hit` | Served from the store; `Age` is the answer's age, and `expires_in` in the body is what is left of its links' validity |
| `X-Cache: Miss` | Delivery was asked; `Cache-Control: private, max-age=N` when the answer was kept for N seconds |
| `X-Cache: Pass` | Nothing is kept for such a request (an id or kind that cannot be one); passed to delivery |

What is kept and for how long is `services/edge/policy.py`: a `200` for at most `TTL_SEC` and never
past its links' validity less `LINK_MARGIN_SEC`; delivery's `404`s and `410` for `NEGATIVE_TTL_SEC`;
nothing else. Every change to an asset's record purges what is kept for it (`services/edge/purge.py`,
fed by the `assets` stream); operators purge by asset, tenant, kind or everything
(docs/runbooks/edge-cache.md, "Operator actions").

## Codes of its own

| Status | Code | When |
|---|---|---|
| 401 | `tenant_required` | No `X-Tenant-Id` |
| 404 | `no_route` | Invoked for another route |
| 502 | `origin_unavailable` | The delivery function could not be asked; try again |
| 500 | `internal` | A fault of ours |
