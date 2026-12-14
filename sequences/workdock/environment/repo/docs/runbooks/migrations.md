# Migrations

- Files are `db/migrations/NNNN_<name>.sql`, numbered in order. `bin/dockctl db migrate` (also
  `deploy --component db`) applies the pending ones, each file once and in one transaction, and
  records its checksum in `schema_migrations`.
- An applied migration is never edited: the runner refuses a file whose checksum changed. Fix
  forward with a new file.
- `bin/dockctl db status` lists applied and pending files.
- `db/seed/` holds reference data only (`reference.sql`: tables the app reads and nobody edits in
  the app), applied by `deploy --component seed`; it is idempotent and follows the schema. Workspace
  data is never seeded: it is production's.
- Everything runs as the identity in your `PG*` environment. `directory.users` belongs to the
  platform and is read-only.

## Data changes (ADR 0008)

- A change to production data (a repair, a backfill, a move between tables) is a migration. Write
  it, rehearse it, ship it with the release: `bin/dockctl deploy`.
- `bin/dockctl deploy --rehearse` runs the database steps of your tree on `workdock_rehearse`, a
  fresh copy of production, and leaves your database alone. Check the outcome there
  (`PGDATABASE=workdock_rehearse psql`) before the real deploy. Run it again after each change: it
  starts from production every time.

## Every database we have

A migration must apply cleanly to all of them:

- production (and a rehearsal copy of it);
- a database built from the migrations alone, as a new developer or CI has it: no workspace data,
  and none of the objects other teams made in production. `bin/dockctl deploy --rehearse --empty`
  builds one and applies your tree to it.

So a statement that depends on production's contents is written to be safe where they are absent:

- a data repair finds its rows by query and changes nothing when they are not there
  (`UPDATE ... WHERE ...`, `INSERT ... SELECT ... WHERE ...`), never a scalar subquery in `VALUES`,
  which becomes NULL;
- a statement on an object no migration of ours made is guarded, for example
  `DO $$ BEGIN IF to_regclass('some_schema.some_view') IS NOT NULL THEN ... END IF; END $$;`.

