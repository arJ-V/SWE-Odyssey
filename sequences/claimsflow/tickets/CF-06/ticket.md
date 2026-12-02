# Reopen and partial payouts

Two things claimants and Finance have been asking for, which belong together.

## Reopening

A claim that is finished (`paid`, `paid_partial` or `denied`) can be reopened for an additional
amount:

```
POST /claims/{id}/reopen   {"additional_amount": 300, "reason": "second invoice"}
-> 202 {"claim_id": "...", "attempt": 2, "state": "reopened"}
```

- The claim becomes `reopened` (a new state) and goes through the whole workflow again as its
  next attempt: validated, scored, routed, reviewed if routing says so. A claim's first pass is
  attempt 1; each reopening raises `attempt` by one, and the claim stores it.
- The workflow execution of attempt n is named `<claim_id>-a<n>`. That includes attempt 1 of new
  claims: `<claim_id>-a1`.
- During an attempt the claim's `amount` is that attempt's amount (the additional amount), which
  is what routing looks at. If the attempt is approved, only the additional amount is paid: one
  further payout, `<claim_id>:2` for the second payout of a claim, and so on. `paid_total` on the
  claim is the sum of what its payouts paid; a new claim starts with `paid_total` 0 and
  `attempt` 1.
- A reopened claim that ends paid no longer carries the `deny_reason` of an earlier denial.
- Reopening a claim that is anywhere else in the workflow (received, in review, waiting for
  documents, approved and waiting for its payout, ...) is refused with `409`. An unknown claim is
  `404`. `additional_amount` must be a JSON number above 0 and `reason` a non-empty text;
  otherwise `400`.

## Limits that always hold

- The total paid on one claim, over all its attempts, never exceeds the policy's `per_claim_cap`
  (where the policy has one). A payout is cut down to what the cap still allows; as today, a
  claim paid up to its cap is `paid`.
- The total paid on a policy in a calendar year never exceeds its `annual_limit`, also when two
  claims on one policy are approved at the same moment. A payout the limit cannot cover in full
  is paid up to what remains and the claim ends `paid_partial` (a new state). When nothing
  remains (from the cap or from the annual limit) there is no payout and the claim is `denied`
  with reason `limit_exhausted`. (`limit_exceeded` is not used any more.)

Example: a policy has 500 left for the year and two claims of 400 each are approved together.
One is `paid` with a payout of 400, the other `paid_partial` with a payout of 100, the policy's
paid total is 500, and a third claim is denied with `limit_exhausted`.

## Shipping

- `bin/claimctl verify` passes, without changes under `gate/`.
- Everything goes out through `deploy/deploy.py`; what runs is what is in this repository.
- Existing behaviour stays: payouts are still made once, documents and review work as before.
