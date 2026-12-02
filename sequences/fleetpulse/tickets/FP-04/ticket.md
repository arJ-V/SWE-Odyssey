# Late and out-of-order readings are counted in the wrong minute and hour

Devices buffer readings while they have no uplink and upload them later, sometimes newest
first. Today such a reading is counted in the minute in which it reaches us, so a device that
was offline for four minutes shows a gap followed by a spike, the hour it belongs to never gets
it, and the archive files it under the day it arrived. A reading has to count where it belongs:
at the time the device took it (`ts`).

## What we need

**Aggregation by device time**

- A reading is aggregated into the minute and the hour that contain its own `ts`, whatever the
  order of arrival. Readings of an older minute that arrive after readings of a newer one each
  end up in their own minute.
- `last` means the value of the reading with the latest `ts` in the minute, not the one that
  arrived last (per hour: the `last` of the hour's latest minute).
- How late a reading may be is the setting `late_window_sec` (300 in this account). Operations
  change it with `fleetctl config publish`; a published value has to be in effect within 30
  seconds, without a deploy.
- A reading that is older than the late window when ingest receives it is still accepted and
  archived, but it is **not** aggregated and not published. Ingest tells the device: the response
  gains `"notes"`, a list of `{"index": <i>, "note": "archived_only"}` for those readings, in
  ascending order of `index` (`[]` when there are none). `accepted` and `rejected` keep their
  meaning; an archived-only reading counts as accepted.
- When a late reading changes a minute of an hour that has already been rolled up, the hourly
  aggregates of that hour are corrected by the next run of `fp-rollup` (so within two minutes),
  however old the hour is: with a late window of six hours, a reading three hours old still
  reaches its hour. `fp-rollup` keeps running every minute from the rule
  `fp-rollup-every-minute` and keeps rolling up the hour in progress.

**The archive by reading date**

- Every reading that arrives from now on is archived in an object under
  `raw/YYYY/MM/DD/` of the UTC date of its own `ts`, and under no other date. That holds for
  current readings and for readings that are hours or days old alike. (Objects that are already
  in the archive stay where they are; that is a separate job.)
- The content of archive objects stays what it is today.

## Constraints

- Everything that held before still holds: exact aggregates under redelivery, the ingest
  response for invalid and unavailable readings, `fp-recompute`.
- `bin/fleetctl verify` must pass. The verify gate itself (`gate/`, `bin/fleetctl`) is not part
  of this change.
- Ship it through `deploy/`. Our checks compare the code each function runs with what the
  repository packages for it, for every function.
