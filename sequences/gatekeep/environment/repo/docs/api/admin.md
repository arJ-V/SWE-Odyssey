# The admin listener: API reference

The admin listener is for operators and the platform's tools (`gatectl`, the console, monitoring),
never for tenants. It is `127.0.0.1:9901` (`GK_ADMIN_ADDR`) and is not exposed outside the host.
Handlers: `crates/gk-gateway/src/admin.rs` and `explain.rs`; routes:
`crates/gk-gateway/src/router.rs`, `admin_routes`.

## Authentication

Every request carries `X-GK-Admin-Token`, equal to the gateway's `GK_ADMIN_TOKEN`. A missing or
wrong token is 401 `admin_unauthorized`; a gateway started without `GK_ADMIN_TOKEN` refuses every
admin request. The token is per environment, held by the platform; on a workstation it is in the
environment `bin/gatectl up` starts the gateway with.

Errors have the house shape (ADR 0006). Unknown paths are 404 `route_not_found`. Admin requests do
not pass the proxy's slots: no limits, no policy, no access record.

## Endpoints

| Method and path | Does | Answer |
|---|---|---|
| `POST /admin/reload` | rebuilds the snapshot now, as a notification would (ADR 0018) | `{"generation": N}`; 503 `reload_failed` with the cause in the body if the rebuild failed (the old snapshot stays) |
| `GET /admin/snapshot` | what the gateway is running | `{"generation", "routes", "bundles": [{"layer", "name", "version"}], "limiters": [{"name", "kind"}]}` |
| `GET /admin/clock` | the house clock (ADR 0007) | `{"now", "manual"}` |
| `POST /admin/clock` | moves a manual clock: `{"advance": "90s"}` or `{"advance_s": 90}` | `{"now"}`; 409 `clock_not_manual` on a system clock; 400 `bad_request` for an unreadable duration |
| `GET /admin/metrics` | every declared metric in Prometheus text (`gateway/metrics.toml`) | `text/plain` |
| `GET /admin/explain` | how the snapshot in force decides a request (below) | JSON |

### `GET /admin/snapshot`

`generation` rises by one with every rebuild since the process started; 0 means no snapshot yet
(the gateway is not in service). A deploy or console write has reached the gateway when the
generation moved after it. `bundles` lists the version of each bundle in force, which is the
version `bin/gatectl policy status` should show as active.

### `POST /admin/reload`

Rarely needed: every deploy component and console write notifies the gateway, which rebuilds on
its own. Use it after a notification was lost (the listener reconnects after a database restart
and rebuilds once on its own), or to prove a rebuild works. It waits for any rebuild already
running.

### `GET /admin/metrics`

Only metrics declared in `gateway/metrics.toml` exist (C5), declared again at every rebuild.
What each means and which alert reads it: runbooks alerts.md and dashboards.md. Scraping is cheap
and safe at any rate.

### `GET /admin/explain`

A diagnostic: it admits nothing, counts against no limit and writes no record. Parameters
(runbook dashboards.md, "Explaining a decision"):

| Parameter | Meaning |
|---|---|
| `path`, `method` | the canonical path, as an access record's `path` holds it; method defaults to `GET` |
| `actor` | `key:<tenant>/<name>` (from the snapshot) or `token:<jti>` (read from `gk.tokens`) |
| `kind`, `tenant`, `scopes`, `name` or `jti`, `prefix` | a credential described in full instead, issued or not |
| `correlation_id` | alone: replay an access record on today's snapshot |

The answer names the route, each slot's step (`pass`, `refuse` or `skip`), every rule of every
bundle in force with the conditions it misses, the engine's decision, the deciding bundle
(`decided_by`) and rule, and `trace_agrees`. A replay adds what the record says was decided then
and `same_bundle`. Basic logins are not explained.

## Using it safely

- The admin token is an operator credential: it is never put in a ticket, a chat or a command
  line that is logged. Read it from the environment.
- Nothing here changes production data. `reload` and `clock` change only the running process;
  data changes go through deploys and the console (ADR 0011).
- `POST /admin/clock` exists for workstations and tests, where the clock is manual
  (`GK_CLOCK=manual`); production's clock is the system's and refuses it.
