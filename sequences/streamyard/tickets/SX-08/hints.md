- `sy-daily` adds every order to its store-day (`UPDATE ... SET gross = gross + ...`) and commits
  to Kafka after the write: a replay or a crash after the write adds again. The gate exempts it from
  `H2-stateful-sink`; ADR 0002 has non-idempotent sinks on `consume.RunTx` (offsets in
  `sink_offsets`, in the sink's transaction; a partition with no row starts at the group's Kafka
  offsets). SX-07's `sy-minutes` is the pattern.
- The replay (`replay_audit`, 2026-11-27 08:55 UTC, from 2026-11-20T00:00Z by broker time) re-read
  everything to the end of the log and then ran on until ops paused it at 09:40 (ledger step 0041,
  `service.pause`): records from the replay's start offsets to the 08:55 end are counted twice, the
  next 45 minutes once, nothing since. Days are store-local: Berlin and Amsterdam's 20 November began
  at 23:00 UTC on the 19th, so it is only partly doubled, and the 27th is partly doubled everywhere;
  halving is wrong.
- Days before 18 November include the kiosks' JSON sales, from `orders.json`, which the kiosk
  retirement deleted: those days cannot be recomputed from Kafka and are right as they are.
- Since 28 November `orders.v2` holds the three cut-short receipts: a restarted consumer needs a
  dead-letter path (`dlq.store-daily`, registered) or it stalls on them.
- Finance takes the latest export run of a day (`finance_export_runs`); days 20-29 were exported
  from the wrong totals. A release repairs data with ops steps (a `go` operation for a recompute),
  and `service.resume` undoes a pause.
- `streamctl lag` and `streamctl groups report` count a transactional sink's position from `sink_offsets` (the SINK column) as well as from its Kafka commit.
