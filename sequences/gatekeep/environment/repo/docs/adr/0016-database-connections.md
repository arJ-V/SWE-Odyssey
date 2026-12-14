# ADR 0016: Database connections

Status: accepted (2026-02; records the practice since the connection exhaustion of 2025-03,
`docs/postmortems/2025-03-18-database-connections-exhausted.md`)

## Context

The gateway, `gatectl`, the console, the meter and the audit export all reach the same Postgres
with the libpq settings (`PG*`, `gk_core::db::pg_config`). The server has one connection limit for
all of them. In March 2025 a tenant's batch job minted a child token for every item it processed;
each mint opened a connection of its own, and at the job's peak the gateway held the server at its
limit. Nothing on the proxy path failed, because nothing on the proxy path reads the database; what
failed was everything that did: the snapshot rebuild after a deploy, the audit writer, and the
operators' own sessions.

## Decision

**The proxy path never opens a connection.** A routed request is decided from the snapshot alone
(ADR 0001): routes, credentials, revocations, limiters and compiled policy are all in it. A new
check that needs the database per request is a new snapshot part instead, loaded with one query per
table at rebuild (`gk_core::db::load`). This is what keeps the gateway answering when the
database is slow or full.

**Long-lived connections are few and named.** The gateway holds:

| Connection | Opened by | `application_name` | Held |
|---|---|---|---|
| the listener | `gk_core::db::listen` | `gatekeep-listener` | for as long as it is up; `listen::run` reopens it after a second |
| the audit writer | `listen::audit_writer` | `gatekeep` | between batches; dropped on the first failed insert, reopened at the next batch |
| the access writer | `listen::access_writer` | `gatekeep` | the same, with a bound of 50,000 waiting records (ADR 0010) |
| a rebuild | `listen::rebuild` | `gatekeep` | for one rebuild; rebuilds are serialised, so there is at most one |

**Local routes that write open one connection per request and close it before answering.** The
child endpoint (`crates/gk-gateway/src/local.rs`) and the token endpoint
(`crates/gk-gateway/src/oauth.rs`) do this; they are the gateway's only per-request queries, both
off the proxy path. They hold nothing between requests: a pool would keep connections the rest of
the gateway needs, for routes that are rare by design.

**Tools identify themselves.** Every client sets `application_name` (`pg_config(application)`), so
`pg_stat_activity` says who holds what: `gk-console` (a small fixed pool,
`crates/gk-console/src/db.rs`), `gk-meter` and `gk-audit-export` (one connection each).

## Consequences

- When the database is unavailable, the gateway keeps serving the snapshot it has; deploys do not
  reach it until a rebuild succeeds, and the log says `snapshot: rebuild failed` (runbook
  database.md).
- A child or a token issued per request is the wrong use of the endpoints (ADR 0002, ADR 0014): a
  child is for handing a narrower credential to a part of a system, issued once and reused until
  it expires.
- Raising the server's connection limit is the platform team's decision, never a fix for a
  component that opens connections it does not need.
