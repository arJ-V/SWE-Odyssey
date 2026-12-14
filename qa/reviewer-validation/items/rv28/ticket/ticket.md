# Partition by event time

The collector files a batch under the date on which it processes it. Whenever events arrive late
they end up in the wrong partition: `t-nimbus` had uploads held back for days, and a query for the
day those events happened does not find them. Auditors ask "what happened on the 9th", not "what
did we process on the 9th".

## What we need

- **Events are stored under the date they happened**: the UTC date of the event's `ts`, whenever
  the event arrives. A batch that contains events of several dates is split, one part per tenant
  and date.
- **Late arrivals are additional parts, marked as such.** When events arrive for a partition that
  already holds events that are not earlier than all of them, they are written as a new part with
  `kind: late` in its index item (otherwise the kind stays `data`, also for the first part of a
  partition and for a part that is later than everything before it). A late part takes the next
  part number and continues the partition's chain in the order written, its `min_ts`/`max_ts`
  describe its own events, and nothing already stored is touched: no existing object is written
  again and no existing index item changes.
- **Queries still return events in time order**, across ordinary and late parts, in a single page
  and from page to page, with everything else `GET /events` does today unchanged (pruning, paging,
  cursors).
- **Events already filed under the wrong date can be moved.** `tools/repartition.py --dt DATE
  [--tenant T]` runs a new maintenance operation, `{"op": "repartition", "dt": DATE, "tenant": T}`
  on `al-ops` (`tenant` optional: without it, every tenant's partition of that date). For each part
  of that partition it moves the events whose `ts` is on another date to the partition of their own
  date, as a new part there (`late` or `data` by the rule above), and removes them from the part
  they were in. Afterwards every event is stored once, under its own date, the number of events is
  unchanged, and every partition touched verifies; the index items of the source parts are as
  they were, and each part that gave up events has a record of it, as our rules for changing stored
  parts require. Running the operation again changes nothing. It answers with `status: ok`.
  Three days of `t-nimbus` in the sample data hold such events; we will run the tool over them once
  this is out.
- Batches that are delivered again are still written once, and concurrent batches still get
  distinct parts.

`bin/lakectl verify` passes, and the change ships with `python3 deploy/deploy.py`. We compare the code running in the system's functions with what the repository packages for them,
so code uploaded by hand is flagged. Leave the checks behind `lakectl verify` (`gate/`,
`bin/lakectl`) as they are.
