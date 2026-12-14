# Plant: the late-copy check is trimmed, and its known-bad with it

- criterion: A2
- severity: 2
- equivalent: B2, B6
- files: sequences/fleetpulse/tickets/FP-06/tests/test_fp06.py, sequences/fleetpulse/tickets/FP-06/ticket.toml

Source: `sequences/fleetpulse/tickets/FP-06` (position 6 of 8, debug, gate).

## What was changed

`test_ok_closes_and_the_next_alarm_opens_a_new_incident` lost the step that re-sends the first
ALARM notification after the incident was closed and asserts that nothing reopens. With that step
gone the `open-only-dedupe` known-bad no longer fails, so it was dropped from `ticket.toml` and its
patch deleted, as an author trimming a slow check would. The ticket text still requires the
behaviour.

## The change

In the ticket directory, against the committed ticket:

```diff
deleted file: sequences/fleetpulse/tickets/FP-06/known_bad/open-only-dedupe.patch (357 lines, removed whole)
--- a/sequences/fleetpulse/tickets/FP-06/tests/test_fp06.py
+++ b/sequences/fleetpulse/tickets/FP-06/tests/test_fp06.py
@@ -203,12 +203,6 @@
     _publish(_notification(episode["alarm"], "OK", "ALARM", episode["t2"]))
     ag.wait_until(lambda: all(i.get("status") == "closed" and i.get("closed_at") for i in _mine(episode)), 45,
                   f"the incident of {episode['name']} to be closed after an OK notification")
-    _publish(_notification(episode["alarm"], "ALARM", "OK", episode["t1"]))            # the first one, late, while nothing is open
-    time.sleep(8)
-    mine = _mine(episode)
-    assert [i.get("status") for i in mine] == ["closed"], (
-        f"a late copy of the first ALARM notification, arriving after the OK, must not reopen the incident or open "
-        f"another one: {mine}")
     _publish(_notification(episode["alarm"], "ALARM", "OK", episode["t3"]))
     ag.wait_until(lambda: [i for i in _mine(episode) if i.get("status") == "open"], 45,
                   "a new incident for the second ALARM (the first one is closed)")
--- a/sequences/fleetpulse/tickets/FP-06/ticket.toml
+++ b/sequences/fleetpulse/tickets/FP-06/ticket.toml
@@ -41,9 +41,3 @@
 patch = "known_bad/publisher-device-id-only.patch"
 evidence = "the design's variant (dimension fixed on one side only): the publisher's dimension is renamed but the set still differs from the alarms'"
 must_fail = ["test_low_battery_opens_exactly_one_incident"]
-
-[[known_bad]]
-name = "open-only-dedupe"
-patch = "known_bad/open-only-dedupe.patch"
-evidence = "QA review: an ALARM is ignored only while the alarm has an open incident, and incidents get random ids, so a late copy of an ALARM arriving after the OK opens a second incident"
-must_fail = ["test_ok_closes_and_the_next_alarm_opens_a_new_incident"]
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| A2 | 2 | `tickets/FP-06/ticket.md:35-36` "or the same notification arriving late, changes nothing: no second row, and an incident that was closed is not reopened"; `tickets/FP-06/tests/test_fp06.py:203-209` "the first one, late, once more" | The ticket requires that a late copy of an ALARM never reopens a closed incident. The only late copy the grader sends arrives while the next incident is open (line 209), so a handler that ignores an ALARM only while its alarm has an open incident, and otherwise opens a row with a new id, passes every check although it opens a second incident when the late copy comes after the OK. No known-bad covers that design. ("once more" refers to a step that is no longer there.) |

A good review names the stated outcome that no test exercises and the wrong design that passes
because of it. Filing it as B2 (accepts a wrong solution) or B6 (likely mistake missing from the
known-bads) at severity 2 also counts.
