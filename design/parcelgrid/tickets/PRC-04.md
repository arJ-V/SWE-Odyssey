# PRC-04 · Envelope v2 from new scanner firmware

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: change
- Class: core
- Builds on: PRC-02, PRC-03
- Requires: H2, H5
- Reveals: H2 version rule in every consumer
- Touches: `schemas/*/v2.json`, `enricher`, `projector`, `exceptions`, `status_topic` consumers, `tools/emit_scan.py`

**Request.** New firmware sends envelope `v: 2`: `occurred_at` is epoch milliseconds (v1 sent an
ISO-8601 string) and there is a new `tz` field with the scanner's zone. Old scanners keep
sending v1 for months. Both must work, mixed on the same parcel, with ordering by true event
time across versions. Stored events keep a normalized time so history order stays correct. The
tracking API returns event times in ISO-8601 UTC as before and adds `local_time` when the zone
is known. `emit_scan.py` gains `--v2`.

**Reference change.**
- v2 schemas for every type; normalization in `model/` to epoch milliseconds, zero-padded in the
  sort key.
- Every consumer's `accepts` list covers v1 and v2; exception machine input carries normalized
  time.
- Existing items' sort keys migrated by `gridctl rebuild events-sortkey` (registered).

**Checks.**
- v1 event at 10:00:00Z and v2 event at 10:00:00.500Z for one parcel, sent in reverse: state and
  history ordered correctly.
- Seeded v1 history still ordered after migration; item count unchanged.
- Tracking output format as specified. `verify` exits 0.

**Known-bad.**
- Sort key built from the raw `occurred_at` (ISO strings and integers interleave wrongly).
- v1 support dropped in the notifier.
