# Runbook: releasing a change

A release is an upgrade of production: the new tree's `cdcctl deploy --all` runs against the
source and the warehouse the previous release left. Everything the release needs to change in
production ships in the tree.

1. Make the change. Source changes are `source/ops/` steps (ADR 0007), schema changes are
   migrations, row repairs and backfills are `warehouse/ops/` steps of a registered kind (ADR
   0008). Pick numbers above the highest applied (`cdcctl ops list`).
2. Rehearse every source op and warehouse op on a clone (`rehearsal.md`): `cdcctl rehearse new x`,
   `cdcctl --rehearsal x deploy --all`, drive the storefront's writes with `cdcctl rehearse sql x`,
   `cdcctl --rehearsal x sync-once`, `cdcctl --rehearsal x verify-parity`.
3. `cdcctl verify` (the gate, then the marts, exports and dq rules against an empty schema).
4. `./gradle test` for the modules you touched (`gradle :apply:test`).
5. Deploy: `cdcctl stop`, `cdcctl deploy --all`, `cdcctl run`. Check `cdcctl status` and
   `cdcctl verify-parity` for the tables you changed.

What deploy does, in order: `build`, `source_ops`, `warehouse` (attach production's warehouse if
the tree has none, then migrations), `warehouse_ops`, `marts`, `exports`, `schedules`. It is
idempotent and starts nothing.
