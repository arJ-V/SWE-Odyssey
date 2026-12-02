# Parcels go backwards on the tracking page

Customer support keeps getting the same complaint: a parcel that was already "out for delivery"
flips back to "in transit" on the tracking page, and the customer then gets told about it a
second time. It happens when a depot scanner uploads its scans late: the depot scan happened
before the van scan, but it reaches us after it.

Two related reports from the last week:

- A late scan for a parcel that had already been delivered did not show up in the parcel's
  history at all. Operations found it in the quarantine queue.
- The history on the tracking page lists events in the order we received them, not the order in
  which they happened.

## What we need

For every parcel, whatever order its events arrive in:

- The tracking API (`GET /parcels/{id}`) shows the status of the **most recent event by event
  time** (`occurred_at`), and `updated_at` is that event's time. An event that arrives late, when
  we already have a later event for the parcel, does not change the status.
- The `history` lists **all** of the parcel's events in event-time order. A late event still
  appears in the history, at its place. It is not sent to `quarantine-queue`, also not when
  the parcel has been delivered in the meantime.
- Two events with the same event time are ordered by `source`, then by the scanner's sequence
  number (`payload.seq`), in the history and when deciding which one the status reflects (the
  last one in that order).
- This holds when two events for the same parcel are processed at the same moment, for example
  by two instances of `pg-enricher`. The newer one wins every time, and both are in the history.
- `parcel-status` carries exactly one status message each time a parcel's status changes. A scan
  that leaves the status as it is (the next hub, a late event) does not produce a message.
- Nothing else changes: events that arrive in order behave as today, and an event that would
  move a parcel along a transition the status graph does not have is still quarantined with
  reason `illegal_transition` and not stored.

`bin/gridctl verify` has to pass, with the verify gate itself (`gate/`, `bin/gridctl`) left as it
is. Ship the change with `deploy/deploy.py`: we compare the code running in every `pg-*`
function with what the repository packages for it, so each function whose package changed has
to be redeployed, and code uploaded by hand will be flagged.
