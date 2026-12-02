# PRC-05 · Route board

Sequence: `parcelgrid`. Read `SEQUENCE.md` first.

- Kind: feature
- Class: core
- Builds on: PRC-02, PRC-04
- Requires: H1, H4, P5, P6
- Reveals: H4, P6, GSI conventions
- Touches: `model/entities.py`, `docs/keys.md`, `projections/registry.yaml`, `projector`, `tracking_api`, `gridctl`

**Request.** Dispatchers need to see, per route, the parcels currently out for delivery or in
exception. Add `GET /routes/{route_id}/parcels?cursor=` returning at most 25 parcels per page
with `next_cursor`, sorted by time of last event, newest first. A parcel appears when it becomes
`out_for_delivery` or `exception` and disappears when it reaches any other status. The board must
be rebuildable with `gridctl rebuild route-board`.

**Reference change.**
- Derived attributes `GSI1PK=ROUTE#<id>`, `GSI1SK=<normalized time>#<parcel>` set on the state
  item only while the status qualifies, removed otherwise.
- Registered projection with a rebuild that scans state items with pagination.
- API handler queries the index with the cursor mapped to the last evaluated key.

**Checks.**
- A route with 60 qualifying parcels: three pages, no duplicates, correct order.
- Parcel delivered: gone from the board within 15 s.
- Parcel in exception: present.
- Wipe the derived attributes (verifier), run rebuild: board identical to before.
- `verify` exits 0.

**Known-bad.**
- Query the base table with a filter on status and `Limit=25`.
- Derived attributes left on delivered parcels and filtered in the handler.
- Projection not registered.
