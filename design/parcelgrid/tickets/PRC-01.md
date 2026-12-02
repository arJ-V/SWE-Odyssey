# PRC-01 · Parcels go backwards on the tracking page

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: debug
- Class: core
- Builds on: base
- Requires: H1, H5
- Reveals: H1, H5, entity write path
- Touches: `enricher`, `model/entities.py`, `tracking_api`, `projector`

**At the base.** The state entity's `apply()` overwrites unconditionally, and the tracking
handler sorts history by arrival sequence.

**Request.** Customers see a delivered parcel flip back to "in transit" when a depot scanner
uploads late. The tracking page must show the status of the most recent event by event time, and
the history in event-time order, regardless of arrival order. A late event still appears in the
history. Two events with the same event time are ordered by source then sequence.

**Reference change.**
- State write conditioned on `occurred_at` being greater than the stored one (ties by source,
  sequence).
- History query relies on the sort key order; handler stops re-sorting by arrival.
- Projector ignores state stream records that did not change status.

**Checks.**
- Events emitted in order delivered, in-transit (earlier event time): state stays delivered;
  history lists both in event-time order.
- Tie case ordered as specified.
- A rejected conditional write does not send the record to quarantine or raise.
- `gridctl verify` exits 0.

**Known-bad.**
- Read-then-write comparison in the enricher (race between shards' batches).
- Late events dropped from history.
