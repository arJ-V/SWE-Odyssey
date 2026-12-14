# ADR 0008: Data changes ship as migrations, rehearsed on a copy of production

Status: accepted

## Context

Fixes to production data used to be typed into a production psql session, or written into the seed
"for next time". The first left no record and could not be reviewed; the second never reached
production, because production is not built from the seed. Twice a migration that worked on a
developer's database failed on production, and once the other way round.

## Decision

- **A change to production data is a migration**, reviewed and shipped like any other
  (`db/migrations/`, `docs/runbooks/migrations.md`). Nobody edits production by hand, and
  `db/seed/` holds reference data only.
- **Rehearse before shipping.** `bin/dockctl deploy --rehearse` makes `workdock_rehearse`, a fresh
  copy of production, and runs the release's database steps on it: what the release will meet,
  without touching your database. Look at the result with `PGDATABASE=workdock_rehearse psql`.
- **Every migration applies to every database we have**: production, a rehearsal copy, and a
  database built from the migrations alone (a developer's, CI's). `bin/dockctl deploy --rehearse
  --empty` checks the last. A data repair finds its rows by query and does nothing where they are
  absent; a statement on an object the migrations did not make is guarded.

## Consequences

A rehearsal costs a few seconds: run one for every release that changes data or drops anything. A
repair is written against what production holds, so it is reviewed with the rehearsal's output.
