# The database

Postgres holds the gateway's configuration, production's credentials and settings, and the audit
schema (`db/README.md`, docs/architecture.md). The gateway reads it only to rebuild its snapshot
and on its two writing local routes (ADR 0016); requests are answered from the snapshot. These
are the rules for keeping that true, and for reading the database when it is not.

## Working on production

- Nobody leaves a transaction open on production. A session idle in a transaction holds its locks,
  and one lock held for an hour stalled every rebuild behind a migration
  (`docs/postmortems/2025-11-17-snapshot-rebuild-stalled.md`). Read in autocommit; open a
  transaction only to write, and end it in the same breath.
- Production is changed through the console and releases (ADR 0011), never by hand. A row edited
  in `psql` is undone or contradicted by the next deploy, and nothing records who made it.
- History queries (`audit.access`, `audit.events`) are bounded by time: `bin/gatectl traffic
  --since` or `--day`, never a scan of the whole fortnight to answer a question about an hour.

## When the gateway does not pick up a change

- `GET /admin/snapshot` is the truth: a change has reached the gateway when the generation moved
  after it (ADR 0018). The log says `snapshot: generation N` for each rebuild and
  `snapshot: rebuild failed: <why>` for each failure.
- `rebuild failed: database: ...` means the gateway could not connect: look at the server's
  connections (below), not at the change.
- A rebuild that neither succeeds nor fails is waiting for a lock. `pg_stat_activity` shows it
  (`application_name = 'gatekeep'`, `wait_event_type = 'Lock'`) and what it waits behind:
  `pg_blocking_pids(pid)`. Deal with the blocker, then let the queued rebuilds run; do not restart
  the gateway, which then has no snapshot at all until the lock is gone.
- A gateway instance is in service only once its generation is above 0.

## Connections

- Every client names itself (`application_name`): `gatekeep` (writers, rebuilds, the child and
  token endpoints), `gatekeep-listener`, and each tool its own name. Count by name first:
  `SELECT application_name, state, count(*) FROM pg_stat_activity GROUP BY 1, 2`.
- Many short-lived `gatekeep` connections are a local route under load (ADR 0016). Find the
  credential in the gateway's log and talk to its tenant; the endpoint is not changed during the
  incident.
- The server's connection limit is the platform team's. It is never raised to make room for a
  client that should not need the connections.

## Migrations

- `db/README.md` is the procedure; ADR 0020 says what to do when two branches take the same
  number.
- A migration that alters a table the snapshot reads (`gk_core::db::load` lists them) takes that
  table's exclusive lock. Such a release is rehearsed on a copy of production first
  (`bin/gatectl deploy --rehearse`, runbook local-dev.md) and deployed when no operator session is
  open on it.
- A migration that changes production rows is the release's record of that change (ADR 0011). It
  states what it changes in its comment, in terms of the rows, never of who asked.

## On a workstation

The database is a copy of production (`db/README.md`). `odyssey-reset` puts it back; then
`bin/gatectl deploy --all`. A workstation's database may be experimented on freely, but anything a
change depends on is a migration or a seed in the change, never a row added by hand.
