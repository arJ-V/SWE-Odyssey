- Every release runs its expand and backfill migrations while the previous version of the app keeps
  serving, then starts the new version beside it; nothing may fail for either version meanwhile.
- Web and worker boot from the schema dump the release ships, `db/schema_cache.yml`, and use it as it
  is even when the database has moved on: a column added by a migration is not an attribute of the
  model until the dump is regenerated (`shiftctl schema-cache`). Processes do not reload code; restart
  them after a change.
- Indexes on existing tables are built concurrently with the house helper, in a migration that does
  not run in a transaction; `shiftctl lint` enforces it.
- Flags are declared in `config/flags.yml` (name, owner, description) and read with
  `Crateline::Flags.enabled?`; `shiftctl verify` fails on a flag read in code but not declared.
- The audit trail is written by database triggers from every change to orders. A column is written
  there as "[redacted]" only when the column carries the redaction marker (a column comment, set by a
  migration helper); customers' email is the one example.
- Errors use the envelope of `docs/api.md`; codes come from `Crateline::Errors`.
- The order's picking list is not the warehouse's only one: a wave's sheet (`Warehouse::WaveSheet`, ADR 0009)
  prints the orders of a whole wave. Partner order events (`PartnerEvents::Payload`, ADR 0010) carry the
  order to the customer's own systems; a key read by a partner that never asked for it is a contract change.
