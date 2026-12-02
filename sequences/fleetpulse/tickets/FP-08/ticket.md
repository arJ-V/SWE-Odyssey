# The archive cannot be parsed, and days are incomplete

Two complaints about the archive (`s3://fp-archive/raw/`), both blocking the compliance export:

1. The analysts cannot parse archive objects with their tools: an object is a run of JSON
   documents with nothing between them.
2. The export for a day is missing readings: readings that were taken late in the evening and
   uploaded after midnight are in objects filed under the next day. Newly arriving readings are
   filed correctly since the late-readings change, but everything written before is not.

They also want to read a device's raw readings without going to the bucket.

## What we need

**Framing.** Every archive object written from now on is newline-delimited JSON: one reading per
line, every line (the last one too) ends with `\n`, nothing else in the object. That holds for
objects written by the delivery stream and for the ones `fp-archiver` writes itself. The
reading on a line is the stream record, as today.

**Repair of what is already stored.**

- A function `fp-archive-repair`, invoked with `{"date": "YYYY-MM-DD"}`, and
  `tools/archive_repair.py --date YYYY-MM-DD`, which invokes it and exits 0 when it ran. The
  deploy identity must be able to invoke it.
- It works on the objects filed under that date (`raw/YYYY/MM/DD/...`). Afterwards every
  reading that was in them is in a newline-delimited object under `raw/YYYY/MM/DD/` of the UTC
  date of its own `ts`: under that date and no other, exactly once, with all its fields and
  values as they were. No object under the two prefixes is left in the old form. (A reading that
  was filed under the next day moves back to its own day; to complete a day, the day after it is
  repaired too.)
- Old objects are not uniform. Documents may be separated by nothing, by spaces or by newlines,
  key order varies, and records may carry fields we no longer write: retired metrics such as
  `signal_dbm`, or a free-text `note`. All of that is kept as it is.
- It must never lose data. An original is removed only after its readings are safely in their
  new objects. An object that cannot be read completely (for example one that is cut off in the
  middle of a record) is left exactly as it is, and the function's answer lists it:
  `"skipped": [{"key": "<object key>", ...}]`.
- It is safe to run again: a second run on a repaired date changes no object under `raw/`.
- Bookkeeping it needs (manifests, markers) lives outside `raw/`.

**Raw readings through the query API.** `GET /devices/{id}/readings?res=raw&from=<epoch>&to=<epoch>`
(both required, at most 24 hours apart, otherwise 400; unknown device 404) answers 200 with
`{"device_id": ..., "res": "raw", "from": ..., "to": ..., "readings": [{"ts": ..., "metrics": {...}}, ...]}`:
every archived reading of the device with `from <= ts < to`, once, ordered by `ts`, read from
the archive, however old.

**Expired minute aggregates.** The query API must never return a minute aggregate whose
`expires_at` has passed, also while the item is still in the table.

## Constraints

- `fp-recompute` keeps working on days in the old form and on repaired days.
- `bin/fleetctl verify` must pass. The verify gate itself (`gate/`, `bin/fleetctl`) is not part
  of this change.
- Ship it through `deploy/`: the repair function has its own directory under `services/`, its
  component and its role policy. Our checks compare the code each function runs with what the
  repository packages for it, for every function, and they run `tools/archive_repair.py` from a
  copy of your repository.
