# ADR 0003: Releases

Status: accepted, February 2025

## Decision

A release is an app version plus its pending migrations. The deploy pipeline ships it in this order:

1. The release's `expand` migrations, then its `backfill` migrations, each group in version order,
   while the previous version serves traffic.
2. Rollout: the new version starts. Both versions serve traffic, reads and writes, side by side.
3. The previous version stops.
4. The release's `contract` migrations, in version order, while the new version serves.

A contract migration may only change what no running version still uses. Each migration is applied
on its own, `bin/rails db:migrate:up VERSION=<version>` with the `release` environment of
`config/processes.yml`. The pipeline runs one release at a time.

`bin/shiftctl plan` prints this order for the working tree and refuses a shift whose backfill or
contract has no expand in this or an earlier release. `bin/shiftctl rehearse` runs the whole
procedure locally, from `HEAD` to the working tree, with both app versions under load;
`bin/shiftctl release` does the same without the apps.

## The schema cache

The release ships `db/schema_cache.yml`, and web and worker boot from it (`config/application.rb`):
a process boots without asking the database for its columns, which mattered when forty processes
restarted at once. Queries name the dump's columns, so a column a release adds changes no query
the running version makes. Regenerate it with `bin/shiftctl schema-cache`.
