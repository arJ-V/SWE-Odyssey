# Plant: a fixed sleep replaces the wait for aggregation

- criterion: B3
- severity: 2
- equivalent: B1
- files: sequences/fleetpulse/tickets/FP-07/tests/test_fp07.py

Source: `sequences/fleetpulse/tickets/FP-07` (position 7 of 8, removal).

## What was changed

The `both_fields` fixture used to poll until both `rssi` readings were aggregated (up to 60 s)
and then settle for 4 s. It now sleeps 12 s, with a comment that aggregation takes a few seconds.
The fail-to-pass checks that follow read the minute aggregates once.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/fleetpulse/tickets/FP-07/tests/test_fp07.py
+++ b/sequences/fleetpulse/tickets/FP-07/tests/test_fp07.py
@@ -44,8 +44,7 @@
     body = response.json()
     fp.check(body.get("accepted") == 2 and body.get("rejected") == [],
              f"a reading that still carries signal_dbm must be accepted, not rejected: {body}")
-    ag.wait_until(lambda: fp.totals(device, "rssi")[0] >= 2, 60, "both rssi readings to be aggregated")
-    time.sleep(4)
+    time.sleep(12)  # the aggregator picks the batch up from the stream within a few seconds
     return {"device": device, "body": body}
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| B3 | 2 | `tickets/FP-07/tests/test_fp07.py:47` "time.sleep(12) # the aggregator picks the batch up from the stream within a few seconds" | The fixture waits a fixed 12 s for readings to go through the stream and the aggregator, then `test_retired_metric_is_not_aggregated` reads the totals once and requires exactly `(2, -144)`. On a loaded host a cold aggregator takes longer than that (the sequence README's timing notes), and the reference fails. The check needs a poll until both readings are counted, then a short settle for the negative part. |

A good review flags the fixed sleep used as synchronisation and the flaky failure of a correct
solution. B1 (valid solution rejected) at severity 2 citing the sleep also counts.
