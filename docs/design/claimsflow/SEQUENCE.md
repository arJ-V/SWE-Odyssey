# claimsflow

<!-- sequence: claimsflow | ticket prefix: CF | tool: claimctl -->

| | |
|---|---|
| Sequence id | `claimsflow` |
| Ticket prefix | `CF` |
| Tool | `claimctl` |
| LocalStack services | `apigateway,dynamodb,events,iam,lambda,logs,s3,sns,sqs,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

Claims handling for an insurer. A claim enters through an API and runs through a state machine:
validation, fraud scoring, routing to automatic approval or a human adjuster, payout and
notification. The sequence fixes the review hand-off, adds a line of business, supplemental
documents, partial payouts and reopening, changes the fraud score scale, removes a bypass, and
ends with a recovery of executions that failed mid-flight.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `claims_api` | REST API `ClaimsAPI` (stage `prod`), Lambda `cf-intake` | `POST /claims`, `GET /claims/{id}` |
| `store` | DynamoDB `claims` (PK `claim_id`; `state`, `version`), `policies` (coverage and limits), `review_tasks`, `payouts` | State |
| `workflow` | State machine `ClaimMachine`, Lambdas `cf-validate`, `cf-fraud`, `cf-route`, `cf-notify` | The claim's path |
| `review` | SQS `review-tasks`, Lambda `cf-complete-review`, `tools/adjuster.py` | Human decision by callback |
| `payout` | SQS FIFO `payouts.fifo` (group = policy id), DLQ `payouts-dlq`, Lambda `cf-payout` | Pays approved claims |
| `documents` | S3 `cf-documents` | Claim documents |
| `audit` | EventBridge bus `cf-bus`, SQS `cf-audit` | Audit trail |
| `fast_track` | Lambda `cf-fast-track`, API flag `fast_track` | Bypass that approves directly |

Operator scripts in `tools/`: `adjuster.py` (`list`, `approve`, `deny`, `fast-track`),
`submit_claim.py`, `seed.py`. Seed: 3 lines of business (`auto`, `home`, `travel`), 150 policies,
90 claims in various states.

## House mechanisms (build into the base)

- **H1 Routing table.** `rules/routing.csv` has one row per line of business, amount band and
  fraud band, giving a route (`auto_approve`, `review`, `deny`). `claimctl build-machine`
  generates the Choice states of `workflow/claim_machine.asl.json` from it; the generated region
  is marked and hand edits there are overwritten on deploy. `claimctl verify` fails if the
  generated region is stale or a line of business has gaps in its bands.
- **H2 Claim states.** `model/claim_states.yaml` lists states and transitions. Every change goes
  through `common/claims.py:transition()`: conditional on `version`, validated against the
  graph, and publishing `ClaimStateChanged` on `cf-bus`. `verify` fails on a direct update of
  `claims.state`.
- **H3 Review tasks.** A review step stores its task token in `review_tasks` with the claim id,
  an assignee and `heartbeat_at`. Adjuster actions go through `cf-complete-review`, which
  resolves the token. Tokens never leave the system.
- **H4 Payout identity.** A payout is identified by `<claim_id>:<payout_seq>`. `cf-payout`
  records it in `payouts` before calling the (simulated) bank and treats a repeat as done.
- **H5 Coverage limits.** `policies` holds per-policy limits per line of business. Paid totals
  are checked against them inside the payout transaction.

`claimctl` subcommands at the base: `deploy`, `verify`, `build-machine`, `show-claim`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | A callback task receives its token only if the task parameters pass `$$.Task.Token`, and `SendTaskSuccess` output must be a JSON string | None |
| P2 | A token is dead once the task times out; calls with it fail; heartbeats need `HeartbeatSeconds` and `SendTaskHeartbeat` | None |
| P3 | In a `Catch` or `Retry` list `States.ALL` must come last, and a Lambda exception is matched by its error type name | None |
| P4 | A Choice state's numeric comparison does not match a string value; the default branch is taken | None |
| P5 | A FIFO queue's DLQ must be FIFO, and a failing message blocks its message group until it is moved after `maxReceiveCount` | None |
| P6 | A message being processed longer than the visibility timeout is delivered again | None |
| P7 | `StartExecution` with a used name and different input fails; with the same input it returns the existing execution | None |
| P8 | `TransactWriteItems` is all-or-nothing and reports which condition failed | None |
| P9 | A presigned PUT cannot limit object size; a presigned POST policy can | Size checked on the object after upload by the scan step |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| CF-01 | debug | Approved claims stay in review | base |
| CF-02 | feature | Pet insurance | CF-01 |
| CF-03 | feature | Supplemental documents during review | CF-01 |
| CF-04 | debug | Claims paid twice and payouts stuck behind one bad claim | CF-01 |
| CF-05 | change | Fraud score changes scale | CF-02 |
| CF-06 | feature | Reopen and partial payouts | CF-02, CF-04 |
| CF-07 | removal | Remove fast-track | CF-02, CF-05, CF-06 |
| CF-08 | incident | Forty executions failed mid-flight | all |

Ticket specifications are in `tickets/`, one file per ticket.
