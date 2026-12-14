# sy-api

The read API (ADR 0010): JSON over HTTP for the dashboards and customer service, read-only, on
`SY_API_ADDR` (`127.0.0.1:8300`, set in its entry of `deploy/services.yaml`) behind the
platform's proxy. docs/api.md is the reference for every resource.

| | |
|---|---|
| Group | none: it reads Postgres only |
| Reads | the tables behind its resources (docs/api.md), and the export directory for finance files |
| Writes | nothing |
| Code | `cmd/sy-api/main.go`; `internal/api/` (`server.go` and `handlers.go` for the first resources, `routes_extra.go` and one file per area for the later ones) |
| Health | `GET /healthz` (the database answers), `GET /readyz` (ready to serve), `GET /v1/status` (build, uptime, namespace, database, pool) |

## How a request is served

- Every route is registered on one `http.ServeMux` with a method and a pattern (`GET
  /v1/orders/{id}`). `internal/api/extra_internal_test.go` builds the server, so two routes that
  conflict fail the tests, and checks that every later route is documented in docs/api.md.
- A request has 30 seconds from its arrival, including the wait for a database connection
  (docs/postmortems/2026-07-08-api-pool-exhausted.md). The pool has 16 connections.
- A 500 never shows its cause to the client; it is logged as `request failed`.
- Lists take `?limit=` (default 100, at most 1000, ADR 0010). Routes registered through `s.read`
  also answer conditional requests (a weak ETag of the body, `If-None-Match`, 304) with a
  `Cache-Control` per route, and the newer lists page with cursors (`next_cursor`); see docs/api.md,
  "Paging and conditional requests".
- It loads the store directory at start (`stores`, `warehouses`); a store added by a ledger step
  appears after a restart.

## Operating it

- `curl -s localhost:8300/readyz | jq .` first: each check (database within 2 s, directory, the
  tables it reads) with its time.
- `curl -s localhost:8300/v1/status | jq .database.pool`: connections in use, idle, and waits for one.
- Slow or failing: postgres-connections.md; the alert is `ApiErrors` (alerts.md).
- After a release that adds a column a resource reads, restart sy-api only once `deploy` has
  finished (release.md, docs/postmortems/2026-04-16-sy-api-bad-deploy.md).

## Where routes are registered

The first resources are registered in `New` (`server.go`) with `s.handle`. The later ones are the
table in `routes_extra.go`, registered with `s.read`, which adds conditional requests; their
lists use `pageParams` and, where they read by time, a bounded window (`pagination.go`). A table
that people read gets a resource in the same release (ADR 0010).
