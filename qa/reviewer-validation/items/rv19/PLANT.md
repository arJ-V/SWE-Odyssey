# Plant: the new attribute has two names in the ticket

- criterion: E1
- severity: 2
- equivalent: A1, A4
- files: sequences/claimsflow/tickets/CF-05/ticket.md

Source: `sequences/claimsflow/tickets/CF-05` (position 5 of 8, change).

## What was changed

The first mention of the new attribute reads `fraud_v2_score`; the backfill paragraph, the hints,
the grader and later tickets use `fraud_score_v2`. This is the leftover of a rename that missed one
occurrence.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/claimsflow/tickets/CF-05/ticket.md
+++ b/sequences/claimsflow/tickets/CF-05/ticket.md
@@ -7,7 +7,7 @@
 ## What we need
 
 **New claims use the new score.** The fraud step asks the vendor's new API. A claim scored from
-now on stores the score as `fraud_score_v2` (an integer, 0 to 1000) and no longer gets a
+now on stores the score as `fraud_v2_score` (an integer, 0 to 1000) and no longer gets a
 `fraud_score` attribute.
 
 **Bands move with the scale.** Low is under 300, medium is 300 to 699, high is 700 and above.
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| E1 | 2 | `tickets/CF-05/ticket.md:10` "now on stores the score as `fraud_v2_score` (an integer, 0 to 1000)" | The pinned attribute is called `fraud_v2_score` here and `fraud_score_v2` in the backfill paragraph (`ticket.md:27`); the grader asserts `fraud_score_v2` (`tests/test_cf05.py:78`). An agent that follows the first statement stores the wrong name on new claims and fails the storage and routing checks. |

A good review catches the inconsistent name of a pinned interface. A1 or A4 at severity 2 citing
the ticket line also counts.
