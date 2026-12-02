# Keys of the `parcelgrid` table

Everything parcelgrid stores is in one DynamoDB table, `parcelgrid`. Its primary key is `PK`
(partition) and `SK` (sort), both strings. It has one global secondary index, `GSI1`, on
`GSI1PK` and `GSI1SK` (strings, all attributes projected), a stream with new and old images, and
an expiry attribute, `expires_at` (epoch seconds).

Every item type is an entity class in `model/entities.py`. This file is the reference for their
key grammars; `gridctl verify` compares the two, so they cannot drift apart. `<name>` stands for
a value.

## Entities

| Entity | Kind | PK | SK | Written by |
|---|---|---|---|---|
| ParcelEvent | source | `PARCEL#<parcel_id>` | `EVT#<occurred_at>#<source>#<seq>` | pg-enricher, bulk loads |
| ParcelState | source | `PARCEL#<parcel_id>` | `STATE` | pg-enricher, bulk loads |
| FacilityTrail | derived | `PARCEL#<parcel_id>` | `TRAIL` | pg-projector, pg-rebuilder |
| Notice | record | `PARCEL#<parcel_id>` | `NOTICE#<notice_id>` | pg-notifier |
| Charge | record | `PARCEL#<parcel_id>` | `CHARGE#<charge_id>` | pg-billing |
| DatasetMarker | record | `META#DATASET` | `DATASET#<name>` | pg-seeder |

Kinds: *source* items are written from scanner events and are the truth; *derived* items are
computed from source items by a projection and can be rebuilt; *record* items say that the
system did something once.

## Reading a parcel

All of a parcel's items share the partition `PARCEL#<parcel_id>`, so one query returns its state,
history, trail, notices and charges. `gridctl show-parcel <id>` prints them.

**ParcelEvent.** `<occurred_at>` is the event time from the envelope, `<source>` the scanner and
`<seq>` the scanner's own counter (`payload.seq`), written with six digits. A parcel's history is
its `EVT#` items in sort-key order. Attributes: `type`, `status` (the status the event reports),
`occurred_at`, `source`, `seq`, `payload`, `v` (the envelope version it arrived in), `raw` (the
envelope as it arrived, as JSON text), `ingest_seq` (where it sat in the stream), `received_at`,
`origin`.

**ParcelState.** One item per parcel. Attributes:

| Attribute | Meaning |
|---|---|
| `status` | the parcel's status (`model/status_graph.yaml`) |
| `legacy_status` | the same status as the old tracking system's code (`OFD`, `DLVD`, ...) |
| `route_id` | the delivery route, from the `registered` event |
| `last_event_key` | `<occurred_at>#<source>#<seq>` of the event the state reflects (the event's sort key without `EVT#`) |
| `last_event_at`, `last_source` | time and scanner of that event |
| `detail` | that event's payload without `seq` |
| `origin` | `stream` when the state was last written from a scanner event, `bulk` when it was bulk-loaded |
| `updated_at` | when the item was last written (wall clock) |
| `expires_at` | only on statuses that are `retained` in the status graph: when the item expires |

**FacilityTrail.** `facilities`: the set of facility codes from the parcel's `in_transit` events.

**Notice.** `event`, `text`, `occurred_at`, `created_at`. **Charge.** `route_id`, `amount_minor`,
`currency`, `delivered_at`, `created_at`.

## The index

`GSI1` is sparse: an item is in the index only while it carries both `GSI1PK` and `GSI1SK`.
Nothing writes those attributes today; the index is reserved for access paths that do not start
from a parcel id. An entity that uses it documents its `GSI1PK` and `GSI1SK` grammar in a table
with those columns, like the one above.
