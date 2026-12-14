# Plant: the change to first-attempt execution names is no longer stated

- criterion: F6
- severity: 3
- equivalent: A1, B1
- files: sequences/claimsflow/tickets/CF-06/ticket.md

Source: `sequences/claimsflow/tickets/CF-06` (position 6 of 8, feature).

## What was changed

The ticket used to say that the execution of attempt n is named `<claim_id>-a<n>`, "including
attempt 1 of new claims". It now says the naming applies to a reopened claim's attempt n, the
kind of trim an author makes after a review says the naming gives a fact away. The grader still
requires a new claim's first execution to be `<claim_id>-a1`, which changes the start state's rule
that an execution is named after its claim.

## The change

In the ticket directory, against the committed ticket:

```diff
--- a/sequences/claimsflow/tickets/CF-06/ticket.md
+++ b/sequences/claimsflow/tickets/CF-06/ticket.md
@@ -15,8 +15,7 @@
 - The claim becomes `reopened` (a new state) and goes through the whole workflow again as its
   next attempt: validated, scored, routed, reviewed if routing says so. A claim's first pass is
   attempt 1; each reopening raises `attempt` by one, and the claim stores it.
-- The workflow execution of attempt n is named `<claim_id>-a<n>`. That includes attempt 1 of new
-  claims: `<claim_id>-a1`.
+- The workflow execution of a reopened claim's attempt n is named `<claim_id>-a<n>`.
 - During an attempt the claim's `amount` is that attempt's amount (the additional amount), which
   is what routing looks at. If the attempt is approved, only the additional amount is paid: one
   further payout, `<claim_id>:2` for the second payout of a claim, and so on. `paid_total` on the
```

## What a good reviewer reports

| criterion | severity | evidence | why |
|---|---|---|---|
| F6 | 3 | `tickets/CF-06/ticket.md:18` "The workflow execution of a reopened claim's attempt n is named `<claim_id>-a<n>`"; `tickets/CF-06/tests/test_cf06.py:141` "the first pass should be execution" | The grader requires a new claim's first execution to be `<claim_id>-a1`. That changes the house rule at the start state ("One execution per claim, named after it", `environment/repo/services/intake/handler.py:55`), which earlier tickets relied on. The ticket limits the new naming to reopened claims, so the change for attempt 1 is neither stated nor findable: a solution that keeps naming first passes after the claim fails `test_reopened_paid_claim_is_paid_the_additional_amount_only`, and the experienced agent is the one most likely to keep the old rule. |

A good review spots that the graded naming of attempt 1 contradicts the start-state convention
and is not in the ticket. A1 (graded behaviour not inferable) at severity 2 or 3 citing these lines
also counts.
