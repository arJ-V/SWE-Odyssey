# API reference

Every route of every REST API, with the function and the code that answers it. The narrative
documents say how to use each API and why it behaves as it does; this reference is where to look up a
route, its success status, its codes and its handler. When a component's `ROUTES` (or `PORTAL_ROUTES`)
changes, the page of its API changes in the same commit (CONTRIBUTING.md).

| API | Who calls it | Identifies the caller by | Function(s) | Component | Page |
|---|---|---|---|---|---|
| `UploadAPI` | customers' clients, the SDK, `tools/upload.py` | `X-Tenant-Id` | `mv-presign` | `upload_api` | [upload.md](upload.md) |
| `DeliveryAPI` | customers' clients, players | `X-Tenant-Id` | `mv-deliver` | `delivery_api` | [delivery.md](delivery.md) |
| `EdgeAPI` | players and grids, in front of delivery | `X-Tenant-Id` | `mv-edge` | `edge` | [edge.md](edge.md) |
| `PortalAPI` | the customer portal, the SDK | `X-Tenant-Id` | `mv-portal` and contributors (ADR 0021) | `portal_api` and contributors | [portal.md](portal.md) |
| `ShareAPI` | partners holding a share token | the token in the path | `mv-shares` | `shares` | [share.md](share.md) |
| `AdminAPI` | the tenant console (`mvctl tenants|contracts|keys|watermarks`) | `X-Operator` | `mv-admin` | `admin_api` | [admin.md](admin.md) |

Operator actions (`mv-ops`, `mv-indexer`, `mv-edge`, `mv-export`, `mv-webhooks`, `mv-billing`,
`mv-analyze`, `mv-release`) are not routes: they are invoked directly with `{"action": ...}` and are
listed in each function's runbook.

## Conventions shared by every API

- **One stage, `prod`.** Inside the environment a stage is reachable at
  `$AWS_ENDPOINT_URL/restapis/<api id>/prod/_user_request_/<path>`; `tools/_client.py` and the SDK's
  `mediavault/endpoints.py` build it from the API's name.
- **Published on purpose.** A route answers only once its component's `REVISION` (or, for a portal
  contribution, `PORTAL_REVISION`) has been raised and deployed (ADR 0008, ADR 0021). Until then the
  stage answers `403 {"message": "Missing Authentication Token"}`, which is API Gateway's answer and
  not ours.
- **JSON in, JSON out**, except the ShareAPI's redirects (`302`) and the files behind links.
- **Errors** are `{"error": "<code>", "message": "<text>"}`. Clients branch on the code; the message
  is for people and may change. `500 internal` carries a request id to look for in the function's log.
- **`404` hides.** An asset of another tenant, an asset the API does not show (ADR 0026), and an id
  that never existed answer the same `404`. No answer tells a caller that something exists where it
  cannot see it.
- **`no_route` (404)** means a function was invoked for a route it does not answer: a component and
  its function disagree, which the component tests are there to prevent.
- **Links expire.** Every URL to a file (an upload, a delivery link, a share redirect) is presigned
  and short-lived (docs/runbooks/capacity.md); ask again rather than keep one.

## Finding a route's code

A function's routes are tables named `ROUTES` (method and path to a Python function) in the modules
named on its API's page; its `handler.py` looks the matched route up in them (the AdminAPI's and the
PortalAPI's handlers merge the tables of several modules and refuse a route two of them claim).
`mv-deliver` answers one route and checks it directly. `common/http.py` holds what the APIs share: `ApiError`, `respond`, `tenant_id`
(`401 tenant_required`), the body and path parameter helpers, and `route()`, which reads the route API
Gateway matched from the event.
