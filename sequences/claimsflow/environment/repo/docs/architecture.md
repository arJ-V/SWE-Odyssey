# Architecture

## The path of a claim

```
client -> ClaimsAPI (prod) -> cf-intake -> claims table (received)
                                        -> ClaimMachine execution

ClaimMachine:
  ValidateClaim (cf-validate)   policy and line checks          received -> validated
  ScoreFraud    (cf-fraud)      score from the fraud vendor     validated -> scored
  RouteClaim    (generated)     routing table: line, amount band, fraud band
     auto_approve -> ApproveClaim (cf-route)                    -> approved
                     QueuePayout  (cf-route) -> payouts.fifo -> cf-payout -> bank   -> paid
     review       -> SendToReview (cf-route, waits for the adjuster)  -> in_review
                     ReviewDecision -> ApproveClaim or DenyClaim
     deny         -> DenyClaim (cf-route)                       -> denied
  NotifyClaimant (cf-notify)    SNS topic cf-notifications
```

Each task of the machine retries, up to three times, the errors that mean its function could not
be run at all (Lambda's own service errors, and a function that did not start in time); errors
raised by the function's code are not retried and go to the task's `Catch` list, which ends the
execution in `WorkflowFailed` unless a more specific entry comes first.

Every state change is announced on the event bus `cf-bus`; a rule sends the events to the queue
`cf-audit`, and `cf-audit-store` writes them to the `claim_audit` table (one row per change, keyed
by claim id and the claim's version).

## Components

| Component | Resources |
|---|---|
| `store` | Tables `claims`, `policies`, `review_tasks`, `payouts`, `claim_audit`; simulator tables |
| `audit` | Bus `cf-bus`, rule `cf-audit-all`, queue `cf-audit`, function `cf-audit-store` |
| `documents` | Bucket `cf-documents` |
| `payout` | Queue `payouts.fifo`, dead-letter queue `payouts-dlq`, function `cf-payout` |
| `review` | Queue `review-tasks`, function `cf-complete-review` |
| `workflow` | Functions `cf-validate`, `cf-fraud`, `cf-route`, `cf-notify`, topic `cf-notifications`, state machine `ClaimMachine` |
| `fast_track` | Function `cf-fast-track` |
| `claims_api` | Function `cf-intake`, REST API `ClaimsAPI`, stage `prod` |
| `seed` | Function `cf-seed` |
| `retired` | Nothing of its own: removes resources that earlier releases deployed |

## API

`POST /claims` opens a claim. The body is checked against `model/api.yaml` (`submit_claim`) and
the fields of the claim's line in `model/lines.yaml`:

```json
{"policy_id": "POL-AUTO-0014", "line": "auto", "amount": "1250.00", "incident_date": "2026-02-11",
 "vehicle_reg": "KX21 MNO", "description": "rear-ended at a junction"}
```

It answers `201 {"claim_id", "state": "received", "upload": {...}}`; `upload` is a form for the
claim form document (see `runbooks/documents.md`). A request the model refuses gets
`400 {"error", "field", "message"}`. A client may choose the claim id (`claim_id`, `CLM-` followed
by capitals, digits and dashes); a second claim with the same id gets `409`. `payout_account` names
a bank account to pay this claim to instead of the policy's.

`GET /claims/{id}` returns the claim as the claimant may see it: state, amounts, the reason of a
denial, what has been paid, the documents on file.

Business checks (does the policy exist, does it cover this line, does the claim carry what the
line requires) are made by `cf-validate` inside the workflow, not by the API: a claim that fails
them is `denied` with the reason, so that it has an audit trail like any other.

## Data

| Table | Key | Holds |
|---|---|---|
| `claims` | `claim_id` | The claim, its `state` and `version` |
| `policies` | `policy_id` | Line, holder, start date, bank account, `limits`, paid totals per year |
| `review_tasks` | `claim_id`, `task_no` | One row per hand-off to an adjuster |
| `payouts` | `payout_id` (index `by_claim`) | One row per payout, `<claim_id>:<payout_seq>` |
| `claim_audit` | `claim_id`, `seq` | The audit trail |

The fraud vendor and the bank are simulated (`runbooks/simulators.md`).

## Where the rules are written down

- Routing and the generated part of the state machine: `adr/0001-routing-table.md`
- Claim states and who may change them: `adr/0002-claim-states.md`
- Review tasks and task tokens: `adr/0003-review-tasks.md`
- Payout identity: `adr/0004-payout-identity.md`
- Coverage limits: `adr/0005-coverage-limits.md`
- Model and rule files: `adr/0006-model-files.md`

`bin/claimctl verify` checks what can be checked from the repository alone.
