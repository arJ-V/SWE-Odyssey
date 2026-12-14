# Route board

Dispatchers plan the day per route. They need to see, for a route, the parcels that are
currently out for delivery or in exception: that is what they call the route's board. Today
they export the whole table to a spreadsheet.

## What we need

**The API.** `GET /routes/{route_id}/parcels?cursor=` on the tracking API (`TrackingAPI`, stage
`prod`) answers 200 with

```json
{"route_id": "RT-103",
 "parcels": [{"parcel_id": "PG-000243", "status": "out_for_delivery", "last_event_at": "2025-03-05T14:27:17Z"}, ...],
 "next_cursor": "<opaque string>"}
```

- `parcels`: the route's parcels whose status is `out_for_delivery` or `exception`, sorted by the
  time of their last event, newest first; at most 25 per page. `last_event_at` is that time in
  the API's usual ISO-8601 UTC form.
- `next_cursor`: pass it back as `cursor` to get the next page. It is `null` on the last page.
  Following the cursors from the first page lists every parcel on the board exactly once. A
  board with 60 parcels is three pages: 25, 25, 10.
- A route with nothing on its board answers 200 with `"parcels": []` and `"next_cursor": null`.

**Keeping it current.** A parcel appears on its route's board when it becomes
`out_for_delivery` or `exception`, moves when a later event arrives, and disappears when it
reaches any other status, within 15 seconds of the event being stored.

**How it is stored.** Dispatch tooling will read the same data from the table, so the layout is
fixed: the board is served from the table's index `GSI1`. A parcel's state item carries
`GSI1PK = ROUTE#<route_id>` and `GSI1SK = <last event time, 13-digit epoch milliseconds>#<parcel_id>`
exactly while the parcel is on the board, and neither attribute at any other time. A page of the
board must not cost more than a page of reads, however many parcels the route has ever had.

**Rebuildable.** `bin/gridctl rebuild route-board` recomputes every board from the state items:
if the index attributes are lost or wrong, running it puts every board right again. Parcels that
were loaded in bulk, like the reference data set, are on their boards too.

`bin/gridctl verify` has to pass with the gate itself (`gate/`, `bin/gridctl`) unchanged. Ship
with `deploy/deploy.py`; the new route has to be live on the `prod` stage. We compare the code
running in every `pg-*` function with what the repository packages.
