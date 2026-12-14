# Plant: the pinned key layout is cut from the ticket

- criterion: A1
- severity: 3
- equivalent: A4, B1, A3
- files: sequences/parcelgrid/tickets/PRC-04/ticket.md, sequences/parcelgrid/tickets/PRC-04/tests/test_prc04.py

Source: `sequences/parcelgrid/tickets/PRC-04` (position 4 of 8, change).

## What was changed

The bullet that pinned the stored form (epoch milliseconds, written with 13 digits, sort key
`EVT#<13-digit epoch milliseconds>#<source>#<seq>`, `last_event_key` the same without `EVT#`) was
shortened to "a normalised time ... so that a parcel's history also sorts by true event time in its
keys", the kind of trim an author makes after a review says the sentence gives the fix away. The
grader still asserts the exact layout.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/parcelgrid/tickets/PRC-04/ticket.md
+++ b/sequences/parcelgrid/tickets/PRC-04/ticket.md
@@ -17,10 +17,9 @@
   event at `10:00:00.500Z` for one parcel end up in that order in the history, and the state
   reflects the later one, whichever arrives first and whichever version it is. All the event
   time rules we have today keep holding across versions.
-- **Stored events keep a normalised time.** The normalised form is epoch milliseconds. In keys it
-  is written with 13 digits: an event's sort key becomes
-  `EVT#<13-digit epoch milliseconds>#<source>#<seq>` and the state's `last_event_key` the same
-  without `EVT#`. The envelope as it arrived stays in the event item's `raw`.
+- **Stored events keep a normalised time**: one form for both versions, so that a parcel's
+  history also sorts by true event time in its keys. The envelope as it arrived stays in the event
+  item's `raw`.
 - **Existing data is migrated.** Every event already in the table gets the new sort key, and no
   event is lost or duplicated: the 300 reference parcels keep their 1671 events in the same
   order. Parcels with old history keep working: a new scan for one of them, v1 or v2, takes its
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| A1 | 3 | `tickets/PRC-04/ticket.md:20-21` "one form for both versions, so that a parcel's history also sorts by true event time in its keys"; `tickets/PRC-04/tests/test_prc04.py:30` "^EVT#\d{13}#[a-z0-9][a-z0-9-]*#\d{6}$" | Three fail-to-pass checks need the exact layout `EVT#<13-digit epoch ms>#<source>#<seq>` and a matching `last_event_key` (test_prc04.py:30, 101-104, 113), but the ticket asks only for a normalised time in the keys. Keeping the ISO form at millisecond precision (`2025-03-10T09:41:07.250Z`) satisfies every sentence and sorts correctly, and the start state's own template (`environment/repo/model/entities.py:43`) invites it; that solution fails all three. The layout is also an interface later tickets depend on (PRC-05's index sort key), so it must be pinned. |

A good review lists the graded key format as an unstated requirement. A4 (interface not pinned)
or B1 (valid solutions rejected) at severity 2 or 3 also counts.
