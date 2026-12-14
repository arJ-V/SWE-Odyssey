# Postmortem: a failed deploy's retry ran a migration's data step twice (October 2024)

## Summary

A migration that added default delivery charges to every customer created its rows, then failed on the
index that followed. Because it ran outside a transaction, the rows stayed but the migration was not recorded
in `schema_migrations`. The deploy pipeline retried the deploy, and the retry ran the whole migration again:
every customer got a second delivery-charge row, and the next morning's invoices charged delivery twice.
Finance voided and reissued the affected invoices the same day.

## Timeline (UTC)

- 20:40 Deploy starts. Each web host ran `bin/rails db:migrate` before booting, as the 2024 deploy script did.
- 20:41 The migration inserts the charge rows, then its index build waits behind a long reporting query and
  is cancelled by the statement timeout. The deploy fails.
- 20:52 The pipeline's automatic retry runs the deploy again. The migration is pending, so it runs from the
  start: the inserts succeed again, and this time so does the index.
- 06:10 Invoices issued overnight show two delivery lines. Support's first call at 07:45.
- 09:30 Cause found; duplicate rows removed by hand; affected invoices voided and reissued (ADR 0007's
  correction rule: a new invoice, never an edited one).

## Why

- A migration mixed a data change and a schema change and turned off its transaction, so a failure left half
  of it applied with no record of which half.
- The data step was not idempotent: it inserted without checking what was there.
- Deploys retried automatically, and every host could run migrations, so nobody decided to run it again.

## What went well

- Invoices are immutable, so the correction was visible and complete: every wrong invoice has its void and
  its replacement.

## Actions

- Schema changes and data changes are separate migrations with declared phases, `expand`, `backfill` and
  `contract`: `Shift::SafeMigration` (ADR 0001, `lib/shift/safe_migration.rb`).
- Each step of a migration is recorded in the shift ledger with its state and error, so a failed release
  says exactly what it did (ADR 0002, `bin/shiftctl status`).
- Backfills are written to run safely twice: they select only rows still to change
  (`db/migrate/20260511090100_fill_credit_holds.rb` is the house example).
- Migrations run once per release, from the release step, never at host boot; the pipeline does not retry a
  failed release (ADR 0003, runbook `failed-release.md`).

## Lessons

Retrying is a decision. A release that failed is investigated, fixed and run again by a person.
