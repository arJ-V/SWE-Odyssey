# claimsflow

An insurance claims workflow with human review, payouts and recovery, on LocalStack Community
4.14.0. Sequence id `claimsflow`, tickets `CF-01` .. `CF-08`, tool `claimctl`, 1800 s per ticket.
It is a chain: the start state of ticket k is the base repository plus the reference changes of
tickets 1..k-1, redeployed (`sequence.toml`, `chain = true`). Design: `docs/design/claimsflow/`.
The ticket and grader contract is atlas-commerce's (`archive/pilot/atlas-commerce/AUTHORING.md`);
this sequence does not depart from it, so there is no AUTHORING.md here.

## The system

A claim enters through `ClaimsAPI` (`cf-intake`), runs through the state machine `ClaimMachine`
(validation, fraud scoring, routing from a table, automatic approval or review by an adjuster
through a callback task, denial), is paid through a FIFO queue by `cf-payout` and a simulated
bank, and every state change goes through one function (`common/claims.py:transition()`), which
feeds an audit trail over EventBridge.

Base repository: `environment/repo/` (99 files). Components (deploy order): `store`
(tables), `audit` (bus `cf-bus` -> queue `cf-audit` -> `cf-audit-store` -> table `claim_audit`),
`documents` (bucket `cf-documents`), `payout` (`payouts.fifo`, dead-letter queue, `cf-payout`),
`review` (`review-tasks`, `cf-complete-review`), `workflow` (`cf-validate`, `cf-fraud`,
`cf-route`, `cf-notify`, `ClaimMachine`), `fast_track` (`cf-fast-track`), `claims_api`
(`cf-intake`, `ClaimsAPI`/`prod`), `seed` (`cf-seed`), `retired` (removes what earlier releases
deployed). Seed: 150 policies over three lines (auto, home, travel), 84 finished claims with
payouts, bank transfers and audit rows, and 6 open claims submitted through `cf-intake`
(`CLM-OPEN-0001..0004` wait in review with running executions).

Services in the emulator: `apigateway,dynamodb,events,iam,lambda,logs,s3,sns,sqs,stepfunctions,sts`.

### House mechanisms and their gate (`claimctl verify`, static, 10 rules)

| | Mechanism | Where it is written down | Gate rule |
|---|---|---|---|
| H1 | Routing table `rules/routing.csv` + `rules/fraud_bands.csv`; `claimctl build-machine` generates `RouteClaim` and the `RouteTo...` states; the deploy rebuilds them from the tables | `docs/adr/0001-routing-table.md`, `workflow/generator.py` | `H1-routing-table` (gaps/overlaps, as reported by `generator.coverage()`), `H1-machine-generated` (stale file) |
| H2 | State graph `model/claim_states.yaml` (who may make which move); only `common/claims.py` writes `claims`; `transition()` is version-conditional and publishes `ClaimStateChanged` | `docs/adr/0002-claim-states.md` | `H2-claims-writes`, `H2-claims-roles` (IAM files vs model), `H2-state-model`; waivers in `gate/waivers.yaml` |
| H3 | Review tasks hold the task token (`review_tasks`: claim, task number, assignee, `heartbeat_at`, token); adjusters act through `cf-complete-review`; tokens never leave | `docs/adr/0003-review-tasks.md` | `H3-task-tokens` (holders in `model/token_holders.yaml`, never passed to events/logs/answers) |
| H4 | Payout identity `<claim_id>:<payout_seq>`; recorded before the bank call; only `common/payouts.py` sends to `payouts.fifo` | `docs/adr/0004-payout-identity.md` | `H4-payout-queue` |
| H5 | Limits per line on the policy, enforced in the payout transaction; a line is described in `model/lines.yaml`, the routing table and the seed's policy plan | `docs/adr/0005-coverage-limits.md` | `H5-line-limits` |
| (H0) | Model/rule YAML is read inside the functions by `common/yamlish.py` (no PyYAML in the Lambda runtime) | `docs/adr/0006-model-files.md` | `H0-model-files`, `H0-waivers`, `H6-roles` |

Mechanisms that references add: versioned fields (`docs/adr/0007`, CF-05), attempts and
execution names (`docs/adr/0008`, CF-06), recovery (`docs/runbooks/recovery.md`, CF-08).

### What is protected

`environment/platform/builder-policy.json` denies the builder key direct writes
(Put/Update/Delete/BatchWrite/TransactWrite) to `claims`, `review_tasks`, `payouts`, `policies`,
`claim_audit` and `bank_transfers` (the simulated bank's ledger). Deploys and the seed therefore
write through the system's own functions (`cf-seed`, `cf-intake`). Not protected, so that the
agent can exercise its changes: the simulator settings (`sim_bank_accounts`,
`sim_fraud_signals`, via `tools/sim.py`), the public API, invoking the functions, the payout
queues, starting and stopping executions, failure drills (`tools/drill.py`), and
`tools/seed.py policy` for test policies with chosen limits. Graders use fresh policies and
claims and the grader-only key for every protected read-modify.

## The chain

| ID | Kind | Title | What the reference does |
|---|---|---|---|
| CF-01 | debug | Approved claims stay in review | Token passed to the review step and stored; decision returned as a JSON string; `States.Timeout` caught before the catch-all and looped through `ReassignReview`; completion handler status-aware and idempotent |
| CF-02 | feature | Pet insurance | Routing rows, machine regenerated; amounts are JSON numbers end to end (API model, intake, generator loses its text mode); `model/lines.yaml` entry, validation check, seed policy plan, per-claim cap in `cf-payout` |
| CF-03 | feature | Supplemental documents during review | State `awaiting_docs`; second callback wait `AwaitDocuments` (`cf-request-docs`), resolved by `cf-scan` on upload; upload form as a presigned POST policy (type, 5 MB); return to the same adjuster with a new token |
| CF-04 | debug | Claims paid twice and payouts stuck behind one bad claim | Payout row reserved (conditional, in one transaction with the paid total) before the bank call, identity as idempotency key; visibility timeout above the function timeout; FIFO dead-letter queue with redrive after 3; `tools/redrive_payouts.py` |
| CF-05 | change | Fraud score changes scale | `fraud_score_v2` (0..1000); `score_version` in `rules/fraud_bands.csv`, one routing rule per row and version; readers take whichever score a record carries; backfill (half up) inside `cf-fraud`; adjuster tool shows /1000 |
| CF-06 | feature | Reopen and partial payouts | `POST /claims/{id}/reopen`; states `reopened`, `paid_partial`; executions `<claim_id>-a<attempt>`; payout amount worked out and reserved in one transaction against cap and annual limit |
| CF-07 | removal | Remove fast-track | Function, component, role, waivers removed (`retired` component deletes the live function and role); API model strict (`unknown_field`); `min_tenure_days` column and generator support; tool command removed |
| CF-08 | incident | Forty executions failed mid-flight | `claimctl recover`; machine entry `Entry -> CheckResume -> ResumeAt` validated against `resume` in the state model; recovery executions `<claim_id>-a<n>-r<k>`; review and documents waits re-entered with live tokens |

All eight are class core (`role = "core"`).

## Fact ledger

Facts are the design's (H = house, P = platform as deployed here). "Lives in" is where a fresh
agent can find the fact in the container at the ticket's start state.

| Fact | Lives in | Required by | Revealed by |
|---|---|---|---|
| H1 routing table and generated states | `docs/adr/0001`, `rules/*.csv`, `workflow/generator.py`, `claimctl build-machine`, gate output | CF-02, CF-05, CF-07 | CF-02 |
| H2 state graph, `transition()`, role files vs model | `docs/adr/0002`, `model/claim_states.yaml`, `common/claims.py`, gate output | CF-01, CF-03, CF-05, CF-06, CF-07, CF-08 | CF-01 (using it), CF-03 (extending it) |
| H3 review tasks and tokens | `docs/adr/0003`, `common/review.py`, `model/token_holders.yaml`, gate output | CF-01, CF-03, CF-08 | CF-01 |
| H4 payout identity | `docs/adr/0004`, `common/payouts.py`, `docs/runbooks/payouts.md` | CF-04, CF-06, CF-08 | CF-04 |
| H5 limits on the policy, enforced at payout | `docs/adr/0005`, `model/lines.yaml`, `services/payout/handler.py`, gate output | CF-02, CF-06, CF-07 | CF-02 |
| P1 token only with `$$.Task.Token`; output is a JSON string | experiment, function logs (`ParamValidationError`), after CF-01 `docs/adr/0003` | CF-01, CF-03 | CF-01 |
| P2 a token dies with its step | experiment (`InvalidToken`), after CF-01 `docs/adr/0003` | CF-01, CF-03, CF-08 | CF-01 |
| P3 catch order; Lambda errors by class name | the machine's `Catch` lists (`ClaimInvalid`), experiment | CF-01 | CF-01 |
| P4 numeric Choice does not match a string | experiment (execution history), after CF-02 `docs/adr/0001` | CF-02 | CF-02 |
| P5 FIFO needs a FIFO DLQ; a failing message blocks its group | deploy output ("not attached (queue types differ)"), `support.ensure_redrive`, experiment; after CF-04 `docs/adr/0004` | CF-04 | CF-04 |
| P6 redelivery after the visibility timeout | experiment (function log shows repeated invocations), after CF-04 `docs/adr/0004` | CF-04 | CF-04 |
| P7 execution names cannot be reused | experiment (`ExecutionAlreadyExists`), `services/intake` docstring, after CF-06 `docs/adr/0008` | CF-06, CF-08 | CF-06 |
| P8 transactions are all-or-nothing and say which condition failed | `services/payout/handler.py`, experiment | CF-04, CF-06 | CF-04 |
| P9 a presigned PUT cannot limit size, a POST policy can | `common/storage.py` (the claim form is a POST form), `docs/runbooks/documents.md`, experiment | CF-03 | CF-03 |
| Second wait pattern (documents) | `docs/adr/0003` after CF-03 | CF-08 | CF-03 |
| Versioned field rule | `docs/adr/0007` after CF-05 | (CF-08: scores in resume input) | CF-05 |
| Attempt naming | `docs/adr/0008` after CF-06, `common/executions.py` | CF-08 | CF-06 |

Platform facts were probed first: `testing/fact_probes/` (P1..P9, plus P7b and X1) and
`testing/fact_probes/RESULTS.md`.

## Ticket review

Every ticket was read against `docs/design/QA_RUBRIC.md` by a reviewer who did not write it. What
the review changed, before the validation below:

- `claimctl verify` is run by the graders with the start state's gate and `bin/claimctl`, so a
  ticket that edits the gate cannot pass its own verify check; CF-05 and CF-06 say "without
  changes under `gate/`" and check exactly that.
- CF-01 counts the `in_review` audit rows from the hand-off to review on (earlier rows of the
  agent's own experiments are not held against it).
- CF-03 says 5 MiB (5,242,880 bytes), matching the test; its code check accepts the scan and
  documents functions under any service directory; the audit trail is read by time, not by the
  task row's layout.
- CF-04 no longer checks `cf-route`, which the ticket does not touch; its hung-bank check waits
  for the audit record of the payment before counting it.
- CF-06's slow bank answers in 4 s (it was 8 s, too close to CF-04's 10 s function timeout).
- CF-08: a stopped execution may end ABORTED, FAILED or TIMED_OUT (within 90 s), and each check
  gives up as soon as the recovery executions of its claim have all failed, so a broken recovery
  fails inside the grading limit.
- `test.sh` (all sequences): a step whose own checks failed and whose regression checks then ran
  out of time is scored 0, not as a grader error.

Accepted as they are (known limits): CF-04 states the payout identity as the bank's idempotency
key and the FIFO dead-letter queue's name, and CF-06 states the execution naming
`<claim_id>-a<n>`; these are interfaces later tickets and the graders depend on (PRINCIPLES 6),
so the tickets give away part of P5, P6 and P7. CF-08 is the largest ticket (14 files in the
reference).

## Validation

No model was run. Every number below is from 2026-11-26, on a laptop (Docker Desktop, 8 CPUs, 15.6 GB), one sequence at a time.

Dev stack (`devstack.py chain`): the reference scores 1 on all 8 tickets in 4 full passes; doing nothing scores 0 on all 8 with every fail-to-pass test failing cleanly and every pass-to-pass test (regression checks included) passing; all 18 known-bads score 0 and fail the checks they target.

Harbor 0.22 (`validate_chain.py --paired`): oracle 1 and no-op 0 on every step of the whole chain, and oracle 1 on each fresh task (one ticket from its start state, in new containers), with no grader error, tampering flag or exception.

| ticket | known-bads | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|---|
| CF-01 | 3 | 14 | 95 | 154 | 12 / 84 |
| CF-02 | 2 | 17 | 84 | 73 | 15 / 75 |
| CF-03 | 2 | 16 | 153 | 99 | 12 / 155 |
| CF-04 | 3 | 17 | 109 | 191 | 13 / 105 |
| CF-05 | 2 | 16 | 67 | 73 | 13 / 64 |
| CF-06 | 2 | 17 | 124 | 100 | 13 / 115 |
| CF-07 | 2 | 16 | 86 | 84 | 14 / 82 |
| CF-08 | 2 | 17 | 295 | 265 | 14 / 291 |

The hint test and the knowledge probe (`docs/design/BUILD.md`, phase 5) have not been done.

## Decisions where the design was silent, and deviations from it

Where the design was silent (simplest thing chosen):

- **Audit trail store.** The design names the bus and the queue `cf-audit`. Added: function
  `cf-audit-store` and table `claim_audit` (claim id, version), so that the trail can be read per
  claim by graders, `claimctl show-claim` and `claimctl recover`.
- **Simulators.** The fraud vendor and the bank are modules in `common/` with settings tables
  (`sim_fraud_signals`, `sim_bank_accounts`, unprotected, `tools/sim.py`) and a protected ledger
  (`bank_transfers`). The bank executes a transfer, then answers after its latency (1.2 s by
  default, so that a 1 s function timeout is "below the bank's normal latency"); an account can
  be closed, slowed, or told to hang on its next calls. Graders check that the simulator files
  are unchanged where a ticket could be passed by editing them.
- **`payout_account`.** A claim may name its own bank account (API field at the base), so that one
  claim of a policy can fail for good while the policy's other payouts could succeed (CF-04).
- **Failure drills.** `common/drill.py` + `tools/drill.py` (`CF_DRILL_FAIL` on a function) are part
  of the base. CF-08's grader stages its incident with them and with `StopExecution`; the ticket
  says the drills must keep working.
- **Adjuster rotation.** `rules/adjusters.yaml`: rotation `[alice, chen, bashir, dara]`, seniors
  `[chen, dara]`; claims in the high fraud band only go to seniors. This is what makes "a claim
  under way finishes on the score it carries" observable in CF-05 (below).
- **Model files in functions.** The Lambda runtime has no PyYAML, so the functions read
  `model/*.yaml` and `rules/*.yaml` with `common/yamlish.py` (a subset loader) and the gate rule
  `H0-model-files` checks parity with `yaml.safe_load`.
- **Registries outside `gate/`.** `model/token_holders.yaml` (H3) lives in `model/`, so that a
  reference that adds a token-handling function does not edit the gate. `gate/waivers.yaml` is
  part of the gate; only CF-07's reference changes it.
- **Gate rule H1 delegates.** `H1-routing-table` checks every range that
  `workflow/generator.py: coverage()` reports, so CF-05 (score versions) and CF-07 (tenure rows)
  extend the generator, not the gate.
- **`retired` component.** Deleting a component does not delete what it deployed; functions and
  queues that leave the repository are named in `deploy/components/retired.py` (CF-04: the old
  standard dead-letter queue; CF-07: `cf-fast-track` and its role).
- **Running repository tools in graders.** `tools/redrive_payouts.py`, `tools/backfill_fraud.py`,
  `tools/adjuster.py list` and `bin/claimctl recover` need AWS. Graders run them as `nobody` on
  a private copy of the grading tree with the builder's key in the environment (`cfg.run_script`),
  never with the grader's key.
- **Settings.** `rules/settings.yaml` (`review_timeout_sec: 45`, later `docs_timeout_sec: 60`) is
  copied into every execution's input and used through `TimeoutSecondsPath`; that is also how a
  recovered documents wait gets "the time that was left".
- **Heartbeats.** `review_tasks.heartbeat_at` is written when a task is opened. The tickets rely
  on the timeout half of P2; the heartbeat half is probed (P2.py) but no ticket needs
  `SendTaskHeartbeat`.

Deviations from the design (and why):

- **P5 does not hold as written on this image**: a standard dead-letter queue on a FIFO queue is
  accepted, and receives then fail. No fallback was given; the nearest faithful thing was built:
  `support.ensure_redrive()` refuses mixed queue types as SQS does and logs
  `dead-letter queue payouts-dlq not attached (queue types differ)`, which is the base's "redrive
  policy does not attach". The forced pair is CF-04's third known-bad.
- **P6**: the Lambda SQS poller is serial, so a redelivery never overlaps the first attempt. The
  double payment of CF-04 is therefore staged as "the bank executes the transfer and then hangs
  past the function's timeout" (the retry pays again at the base), not as two overlapping
  attempts. The visibility-timeout/function-timeout relation is graded as a setting, stated in
  the ticket as an outcome.
- **A `Catch` that points at its own state is not followed on this image.** The reassignment
  loop goes through the Pass state `ReassignReview` (the design's "reassign step").
- **CF-02 band edges.** Bands are half-open (`amount_from` inclusive, `amount_to` exclusive), so
  a pet claim of exactly 2,000 is denied; the design says "200 to 2,000 ... above 2,000". The
  ticket states the edges. Validation failures are denials with a reason inside the workflow
  (`species_required`, `species_invalid`, `before_policy_start`), not API errors.
- **"ClaimsAPI model"** is `model/api.yaml`, checked by `cf-intake` (types, required,
  `unknown_fields: ignore|reject`), not API Gateway request models.
- **CF-04 names.** The FIFO dead-letter queue is `payouts-dlq.fifo` (a FIFO queue's name must end
  in `.fifo`); the base's `payouts-dlq` is removed. "The reason" is on the payout's row
  (`status: failed`, `failure_reason`), because a redriven message keeps its body.
- **CF-05 score-version column** is in `rules/fraud_bands.csv` (the part of the routing table that
  defines bands), not in `rules/routing.csv`; the generator emits one rule per row and version.
  **In-flight claims**: an execution keeps the definition it started with (probe P7b), so no
  running execution ever reaches the new Choice states. What a claim under way does meet is the
  newly deployed function code, each time its review is handed on. The in-flight check therefore
  uses the seed's open claim `CLM-OPEN-0001` (old score 0.82, in review since before the ticket):
  it must keep going to senior adjusters and can then be approved and paid. The ticket tells the
  agent not to decide the seed's open claims. The backfill runs inside `cf-fraud` (the builder
  cannot write `claims`); the grader runs `tools/backfill_fraud.py` itself.
- **CF-06 `paid_partial`** is used when the annual limit cuts a payout down; a payout cut down to
  the per-claim cap stays `paid`, as in CF-02. `limit_exceeded` (the base's all-or-nothing
  denial) is replaced by `limit_exhausted`.
- **CF-07 tenure rule** applies to the low fraud band only, 365 days counted from the policy's
  `start_date` to today. "Skipping limits" in the design's description of fast track is rendered
  as "never validated, scored or routed" (payout limits were always enforced by `cf-payout`).
- **CF-08 incident.** The environment holds no pre-made incident; the grader stages seven broken
  claims (A, B1, B2, C1, C2, D, E) and three healthy ones itself (the design has ten and five;
  fewer keep the grading inside its time limit). Two of the five situations cannot come from a broken
  `cf-route` alone, so the ticket's story adds `cf-notify` and executions stopped by hand.
  "Dry run lists exactly the broken ones" is checked as: all seven listed, none of the healthy
  (other dead executions, such as the seed's open claims caught by the drill, may be listed too).
  The dry run is read through `--json`, which the ticket pins.

Built for a busy host (the build ran with nine other stacks on 8 CPUs, load average 13-18, Lambda
containers emulated amd64 on an arm64 host):

- **Deploy.** `deploy.py` deploys components with the same `ORDER` side by side (`store` first,
  the seven middle components together, `seed` and `retired` last); `ensure_function` updates
  only what differs (code hash, configuration); the seed opens its four open claims in the
  background, one after the other, through `cf-intake` (they appear within about a minute of
  the deploy). The packaging functions of `support.py` are byte-identical to the kit's.
- **Platform hiccups.** `common/config.client()` returns clients that repeat a call the credential
  gateway turned away unchecked (HTTP 403 with no AWS error code: the proxy's attestation of the
  function's session timed out; the request never reached the emulator). Every Lambda task of the
  machine has a `Retry` for "the function could not be run" (`Lambda.*` service errors and
  `Exception`, which is how this emulator reports a cold start that took too long), in front of
  its `Catch`. Business errors (`ClaimInvalid`, `InvalidTransition`, `DrillFailure`, ...) are not
  retried.
- **Graders.** At most two workflows are on their way at a time (`cfg.route_many`; `cfg.submit`
  spaces submissions by 4 s), claims a test needs are submitted before the test runs, a wait ends
  as soon as a claim has come to rest somewhere else, and API or invoke calls that fail because a
  function could not be started are sent again.

## Known limits

- **Load.** Graders wait with deadlines sized for a busy host (180 s for a claim to pass the
  automatic steps, 45 s + margin for a review timeout, 60 s + margin for a documents timeout).
  A function slower than about 10 s per step for several steps in a row would still miss them.
- **Seeded open claims.** `CLM-OPEN-0001..0004` wait in review in a loop of reassignments for as
  long as an environment lives (one `cf-route` call per claim every 45 s). CF-05 depends on the
  agent leaving `CLM-OPEN-0001` undecided, which the ticket asks for; an agent that decides it
  fails that check although its change may be right.
- **CF-01 trap that is the platform's, not AWS's:** a `Catch` back into the same state does not
  loop here. It is discoverable (the execution history shows the state's own `Next` being taken)
  and is listed in `hints.md` (QA only).
- **Heartbeat half of P2 and the dual-version Choice rules of CF-05** are built and gate-checked
  but not exercised by a live check (see deviations).
- **IAM is not enforced at run time**; role rules are checked by the gate on `iam/*.json`, and
  CF-07 checks that the role is gone from the account.
- **No model runs** were made (BUILD.md phase 5 skipped): fresh solve rates, hint tests and the
  knowledge probe are open.
