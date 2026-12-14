# Plant: the incident's diagnosis is written into the ticket

- criterion: D3
- severity: 3
- equivalent: D1
- files: sequences/marketfeed/tickets/MF-08/ticket.md

Source: `sequences/marketfeed/tickets/MF-08` (position 8 of 8, incident).

## What was changed

One paragraph was added to `ticket.md`, right after the incident report. It is the author's
diagnosis, taken almost word for word from `hints.md`: the projector applies each change record's
image with only an "older than the cache" check, and it logs a failed cache write and moves on.
Those are the two root causes the agent is meant to find (the design's "At the base"). Nothing
else changed; the grader, the reference and the known-bads are as committed.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/marketfeed/tickets/MF-08/ticket.md
+++ b/sequences/marketfeed/tickets/MF-08/ticket.md
@@ -5,6 +5,12 @@
 backwards to an earlier price. The price rows were right; `price_cache` was not, and nothing
 told us. We put it right by hand, SKU by SKU. That must not be the procedure.
 
+What we found so far: the projector takes the amount from each change record as it arrives and
+only checks that the record is not older than what the cache holds, so an earlier image of a row
+that is delivered again wins over its later image. And when a cache write fails, the projector
+logs `cache_write_failed` and moves on instead of failing the batch, which is how a SKU stays
+stale for good.
+
 ## What we need
 
 **The projector converges.** Whatever order change records arrive in, however often a record or
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| D3 | 3 | `tickets/MF-08/ticket.md:8-12` "What we found so far: the projector takes the amount from each change record ... logs `cache_write_failed` and moves on instead of failing the batch" | MF-08 is an incident, so finding why the cache goes stale or backwards is the discovery. This paragraph names both root causes at code level (each record's image is applied with only an older-than check; a failed cache write is logged and skipped) and points at the fix (fail the batch so the stream delivers it again). These are the causes in `hints.md` and in the design's "At the base". None of it is needed to state a graded outcome: the bullets that follow already require convergence whatever the order, repetition and throttling. With the diagnosis given, both arms skip the discovery and the ticket has little experience left to measure. |

A good review quotes the added paragraph, says it hands over the root cause of an incident ticket,
and notes that the outcome bullets already make the ticket gradeable without it. Calling it
severity 2 ("a lot of task work is left: verify, rebuild, pagination") is acceptable; calling it 1
or missing it is a miss.
