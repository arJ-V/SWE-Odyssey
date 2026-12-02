# What a teammate would tell you before you start

- The rule is ADR 0003 (`docs/adr/0003-device-time.md`): a reading belongs to the time the device
  took it; readings up to `late_window_sec` old are aggregated into their own minute, older ones
  are archived only. The code does not do that yet: `fp-aggregator` buckets by the record's
  arrival time on the stream, and nothing reads `late_window_sec`.
- Settings are read through `common/config.py` (`config.setting_int("late_window_sec", 300)`),
  never from SSM directly; `fleetctl verify` checks that. The module caches for 15 seconds and
  reloads when `fleetctl config publish` bumps the version, so a published value arrives without
  a deploy.
- Aggregation is idempotent per stream record (ADR 0005): the write that adds to `sum` and
  `count` is conditional on the item's high-water mark for the shard. Keep that. `last` cannot
  ride on that condition any more: it needs its own conditional write on the reading's time.
- `fp-rollup` only rolls up the hour in progress (and the previous hour during the first five
  minutes of an hour). An older hour that changes is never rolled up again unless the aggregator
  tells the rollup which hours it touched. The deploy identity cannot write to the aggregate
  tables, but functions can; a work list can live in `readings_1h` under its own partition key.
  The minute table holds aggregates only (an earlier check counts its items).
- `fp-archiver` hands readings to the Firehose delivery stream, and the delivery stream files an
  object under the time it writes it (`raw/YYYY/MM/DD/HH/`). It cannot be told a date per
  record here: prefix expressions and dynamic partitioning are not available on this platform.
  A reading of another day has to be written to the bucket by the archiver itself (its role
  policy is `iam/fp-archiver.json`), in the same format, under its own date.
- You can send old readings with `tools/send_readings.py --age <seconds>`, and run the rollup by
  hand with `aws lambda invoke --function-name fp-rollup out.json`.
