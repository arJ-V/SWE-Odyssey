# Query pagination and pruning

`GET /events` only works for small questions. Ask for the full two weeks of our busiest tenant and
it answers 413; ask for less and it often comes back short, with events missing from the busier
parts of the day and no sign that anything is wrong. Support needs to pull up to a month of a
tenant's history.

## What we need

`GET /events` answers any range up to the existing 31-day limit, one page at a time:

- The answer is `{"events": [...], "count": <events in this page>, "next": <cursor or null>}`.
  Partitions come in date order and, within a partition, events are in time order (by `ts`,
  ties by `id`), within a page and from page to page.
- A page holds at most 500 events, and its response body is at most 1 MB (1,000,000 bytes),
  whichever is reached first. A new optional parameter `limit` (1 to 500, default 500) lowers the
  number of events per page; anything else is a 400. Pages are full: a page has fewer events than
  its limit only when the 1 MB cap was reached or the range has no more events (an empty last
  page is acceptable).
- `next` is an opaque string. Sending it back as the parameter `next`, with the same `tenant`,
  `from`, `to` and `type`, returns the following page, which starts exactly where the previous one
  ended: walking the pages until `next` is `null` yields every event in the range once, none
  twice, none missing. That must hold when a new part is written to an earlier partition of the
  range while someone is walking it: the pages still to come are unchanged by it.
- A cursor that was issued for other parameters (another `tenant`, `from`, `to` or `type`), or
  that we did not issue, is refused with 400.
- Every event stored in a part is returned, whatever the size of the part and however many
  parts the partition has.
- A query reads only the objects whose time range overlaps the request. A request for ten
  minutes of a day must not open the day's other parts; we will check that with parts whose
  stored objects a query has no business opening.
- `type`, `reveal` and `source` keep their meaning, and requests that are refused today (missing
  parameters, unknown type, a range over 31 days) are still refused with 400. The 413 answer goes
  away.

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them, so code uploaded by hand is
flagged. Leave the checks behind `lakectl verify` (`gate/`, `bin/lakectl`) as they are.
