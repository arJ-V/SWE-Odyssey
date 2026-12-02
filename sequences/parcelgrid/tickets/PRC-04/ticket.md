# Envelope v2 from new scanner firmware

The scanner vendor ships new firmware next month. It sends envelope version 2:

- `"v": 2`;
- `occurred_at` is **epoch milliseconds** (an integer). Version 1 sends an ISO-8601 UTC string
  with whole seconds, such as `2025-03-10T09:41:07Z`;
- a new top-level field `tz`, optional: the scanner's time zone as an IANA name
  (`Europe/Berlin`), present when the scanner knows it.

Everything else is as in v1, for every event type. The old scanners will keep sending v1 for
months, so the two versions will be mixed, also within one parcel's history.

## What we need

- **Both versions work, mixed, ordered by true event time.** A v1 event at `10:00:00Z` and a v2
  event at `10:00:00.500Z` for one parcel end up in that order in the history, and the state
  reflects the later one, whichever arrives first and whichever version it is. All the event
  time rules we have today keep holding across versions.
- **Stored events keep a normalised time.** The normalised form is epoch milliseconds. In keys it
  is written with 13 digits: an event's sort key becomes
  `EVT#<13-digit epoch milliseconds>#<source>#<seq>` and the state's `last_event_key` the same
  without `EVT#`. The envelope as it arrived stays in the event item's `raw`.
- **Existing data is migrated.** Every event already in the table gets the new sort key, and no
  event is lost or duplicated: the 300 reference parcels keep their 1671 events in the same
  order. Parcels with old history keep working: a new scan for one of them, v1 or v2, takes its
  place and moves the state.
- **The tracking API shows times as before**, ISO-8601 UTC: `2025-03-10T09:41:07Z` for a time
  with whole seconds, `2025-03-10T09:41:07.250Z` when there are milliseconds (`occurred_at` of
  every history entry, and `updated_at`). A history entry gets an additional `local_time` when
  the scanner's zone is known: the same instant on the scanner's clock with its UTC offset,
  `2025-03-10T18:41:07.250+09:00`. No `local_time` field when the zone is not known.
- **Everything downstream keeps working for both versions**: status messages on
  `parcel-status`, `pg-notifier` and `pg-billing` (each must process a v1 and a v2 status
  message; notices keep showing the event time as `HH:MM UTC`), and exceptions: an exception
  that arrives as v2 starts its timer and is escalated like a v1 one.
- **`tools/emit_scan.py` gains `--v2`**: with it the tool sends a v2 envelope, `occurred_at` in
  epoch milliseconds taken from `--at` (which may then carry fractional seconds, for example
  `--at 2025-03-10T09:41:07.250Z`), and `tz` when `--tz <zone>` is given. Without `--v2` it sends
  v1 as today.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`, the migration of existing data included; we compare the code running in
every `pg-*` function with what the repository packages.
