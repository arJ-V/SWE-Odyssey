# Database

Postgres 17, database `gatekeep`. The gateway and `gatectl` connect with the standard PG* settings
(on a workstation, the `builder` role).

- Schema `gk` is ours: every table is created by a migration here.
- Schema `audit` is the platform's: `audit.events` (ADR 0005) and `audit.access` (ADR 0010) may be
  inserted into and read, nothing else (docs/architecture.md).

## Migrations

`db/migrations/NNNN_<name>.sql`, applied in order by `gatectl deploy --component schema` (also
`gatectl migrate`), each in one transaction that `gatectl` opens: a migration never contains
`BEGIN` or `COMMIT`. Every migration's sha256 is in `db/migrations.sum`
(`sha256sum db/migrations/NNNN_<name>.sql`, two spaces, file name); an applied migration never
changes. Numbers are never reused (`C2-migrations`). Qualify every name (`gk.tenants`).

## Seeds

`db/seed/*.sql`, run by `gatectl deploy --component seed` in name order, after the migrations
(`deploy --all` runs schema, seed, config, policies, build). Seeds hold the reference data this
repository owns (the scope catalog) and are upserts: running them twice changes nothing.

Everything else in the database is production's: tenants and plans, issued credentials, tenant
settings, pushed policy versions, the audit trail and access records. It is changed through the
console (`gatectl tenants`, `credentials`, `settings`, `policy push`; ADR 0011), and a change a
release depends on ships as a migration. A workstation's database starts as a copy of production;
`db/dev/fixture.sql` (`tools/dev_seed.sh`) adds two throwaway tenants for experiments.

No `now()` or other database clock anywhere (ADR 0007): times are Unix seconds of business time,
written by the gateway, the console or a migration.
