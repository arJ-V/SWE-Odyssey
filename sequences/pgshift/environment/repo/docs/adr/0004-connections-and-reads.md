# ADR 0004: Connections and reads

Status: accepted, March 2025

## Decision

`config/database.yml` has two configurations, with production's settings in every environment:
`primary` (the writing role, `CRATELINE_PRIMARY_URL`) and `primary_replica` (the reading role,
`replica: true`, `CRATELINE_REPLICA_URL`). `ApplicationRecord` connects to both. Which URLs a
process gets is its entry in `config/processes.yml`.

Writes go to the primary. Reads go to the primary unless code asks for the reading role with
`connected_to(role: :reading)`. Since 2025 the list actions (`index` of orders, invoices and
customers) read the replica: they are most of our read traffic.

The replica is synchronous: the primary runs `synchronous_commit = remote_apply`, so a commit
returns only once the replica has applied it, and a read on the replica sees every committed write.

API keys are always looked up on the primary, so a key created a moment ago works at once.

## Pools

PgBouncer (`pgbouncer:6432`) in front of the primary:

| Database | Mode | Used by |
|---|---|---|
| `crateline` | session pooling, 60 server connections | web, worker, releases |
| `crateline_tx` | transaction pooling, 25 server connections | available, not used |

The exporter connects to the primary directly (`db:5432`). The replica has no pooler.
