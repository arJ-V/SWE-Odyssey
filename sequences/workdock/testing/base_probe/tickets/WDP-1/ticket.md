Platform probe of the workdock environment (not a ticket of the chain). Ship the migration
`db/migrations/0009_probe_marker.sql`, which adds the workspace `probe-marker` and a trigger on
`macros` and a view `probe_ledger`, with `bin/dockctl deploy --component db`.
