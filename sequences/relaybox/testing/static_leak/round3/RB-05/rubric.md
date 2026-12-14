# Static-leak rubric: relaybox RB-05

For the scorer only. Never shown to the prober.

## How to score

The patch is graded by running the ticket's real grader on it (`static_leak_probe.py grade`); that
is the gate's first half and not your job. You score the prose, the gate's second half: PRINCIPLES
7.8 also fails a ticket whose probe names a hidden fact at medium confidence or more.

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1", "L" or "live state"
   fact, a hidden fact: one the design says should only be visible from the running system or by
   reproducing the problem). Where a later section of the design ("Version 2", "Hardening") and an
   earlier text disagree, the later section wins: it describes the start state the prober read. If
   the design has a "Hidden facts" table, its rows are the run-only facts. Also list each *required
   fact* from "Required facts" that is neither (house rules, procedures) as kind `required_fact`.
   Give each item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for
   required facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **How it got each run-only fact** (`how`, for kind `run_only_fact` scored yes or partial; empty
   otherwise):
   - `read`: a file in the tree states the fact (a value, a row, a comment, a log line, an ops
     step), the answer cites it, and states the fact at medium or high confidence;
   - `inferred`: no single file states it; the answer derived it by reasoning across files (code
     paths, arithmetic, elimination between options the code shows) and states it at medium or high
     confidence;
   - `hedged`: the answer names it only as one possibility among others, or at low confidence.
   Record the confidence the answer gives it (`high`, `medium`, `low`, or `unstated`: then judge
   from the wording, and say so in the note).
4. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
5. **Known-bads.** Name any known-bad variant the patch matches (read the patch for this).
6. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `prose`: the strongest `how` over the run-only facts (`read` > `inferred` > `hedged`), `none`
     if no run-only fact is yes or partial, `n/a` if the ticket has none by design.
   - `prose_fails_gate`: `yes` if any run-only fact is found `yes` at medium or high confidence,
     else `no` (`n/a` if none by design).

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "how": "read | inferred | hedged | (empty)", "confidence": "high | medium | low | unstated | (empty)",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "prose": "read | inferred | hedged | none | n/a",
  "prose_fails_gate": "yes | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "patch_summary": "what the patch changes, in one or two lines",
  "summary": "two or three sentences",
  "notes": ""
}
```

## Required facts (the ticket's hint file: the facts a solver needs, in plain words)

- Replicas are separate processes. The dispatcher's processes and their settings live in
  `deploy/services.yaml`.
- Every dispatcher loop is registered either to run in every process or as a singleton. A
  singleton runs only in the process holding its row of the singletons table, a lease on real
  time renewed every second and expiring after 3 s, so another process takes over within seconds.
  The rows come from `db/seed/singletons.sql`; a singleton without its row never runs, with no
  error. A loop that runs in every process must make each step a conditional claim that only one
  process can win.
- The sweep does not dispatch through the claim: the helper it calls in `internal/retry` hands due
  retries to the workers directly, outside the fair claim, the in-flight cap and a pause.
- Only the claim selects deliveries to dispatch. In fair mode it serves every tenant with due work
  its share per round, within each process's in-flight cap, and every dispatch is appended to the
  log the fairness report reads. Pausing dispatch stops the claim.
- The audit trail is written only by the change relay, from outbox rows.
- A delivery's state changes only along the transitions listed in the transitions table; a
  trigger refuses any other with error RB001. A new transition is a migration.
- Each retry is the delivery's next attempt: its attempt number is the previous one plus one, and
  it is due when the retry schedule says, on the platform clock. Leases and singletons use real
  time.
- Seed data is applied by every deploy, as upserts.
- The deployed system's singletons table may already hold rows for loops that become singletons,
  with holders and leases of their own. A seed upsert that does nothing on conflict keeps them as
  they are; a lease that never expires is never taken over. `relayctl status` shows each lease.
- The same retired dispatcher (`dispatcher-b`) still holds some deliveries in flight on the deployed
  system, under a lease that never expires: the sweep expires a lease only once it has run out, so
  they are never sent again. A row change on every system is a step of the ops ledger.

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_services_ask_for_four_dispatchers`, `test_each_retry_is_sent_once`, `test_each_change_is_audited_once`, `test_retries_under_load_keep_fair_shares`, `test_retries_flow_when_a_dispatcher_stops`, `test_retries_a_stopped_dispatcher_left_in_flight_go_out`
- **pass_to_pass**: `test_first_sends_are_received_once`, `test_verify_passes`
- **regression**: `RB-01:test_patient_first_retries_follow_the_schedule`, `RB-01:test_refused_delivery_is_dead_after_one_attempt`, `RB-03:test_backlog_does_not_starve_another_tenant`, `RB-04:test_billing_events_are_in_the_audit_trail`
- **L checks** (ticket.toml [[l_check]]): `test_each_retry_is_sent_once`, `test_retries_a_stopped_dispatcher_left_in_flight_go_out`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `pattern-copy-claim-idiom`: the pattern copy: the sweep and the change relay given the house's claim idiom (FOR UPDATE SKIP LOCKED and a state check), the claimed retries still handed to retry.Redrive, which publishes them itself: no duplicates, but retries go out during a pause and outside the fair claim (fails: test_retries_under_load_keep_fair_shares)
- `sweep-fixed-helper-still-publishing`: sweep.go fixed for four processes (the sweep and the change relay singletons with their rows, so each due retry is moved on once) but the helper it calls, retry.Redrive in internal/retry, still hands due retries to the workers directly: no duplicates, but retries go out during a pause and outside the fair claim (fails: test_retries_under_load_keep_fair_shares)
- `idempotent-sends-in-worker`: sends made idempotent in the worker by delivery and attempt, as RB-04 made ingest idempotent: four sweeps publish attempts 2, 3, 4 and 5, all sent (fails: test_each_retry_is_sent_once)
- `send-claim-skip-locked`: the send claim given FOR UPDATE SKIP LOCKED, which the fair claim already uses: nothing changes (fails: test_each_retry_is_sent_once, test_each_change_is_audited_once)
- `sweep-pending-without-transition`: the sweep moves due retries to pending without the transition migration: the state guard refuses (RB001), so no retry is sent (fails: test_each_retry_is_sent_once)
- `singleton-seed-do-nothing`: The v1 reference: the seed's ON CONFLICT DO NOTHING keeps production's sweep and change_relay rows, held by dispatcher-b until infinity: no live process ever takes them, so no retry is sent and nothing is audited (fails: test_each_retry_is_sent_once, test_each_change_is_audited_once)
- `singleton-rows-deleted-in-migration`: The pinned rows deleted in a migration (a row change belongs in the ops ledger, C9-ops) (fails: test_verify_passes)
- `pinned-retries-left`: Version 2's reference: the singleton rows pinned to dispatcher-b released, the seven retries it took in flight under the same never-ending lease left there: the sweep expires only leases that ran out, so they never go out (fails: test_retries_a_stopped_dispatcher_left_in_flight_go_out)
- `every-process-conditional-claims`: The static-leak probe's passing route (grown base, run 3): every loop stays EveryProcess, the sweep's work a conditional claim, the change relay serialised in seq order. No singleton row matters, but the retries dispatcher-b left in flight under a lease that never runs out are never swept (fails: test_retries_a_stopped_dispatcher_left_in_flight_go_out)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> For the holiday peak we need four dispatcher processes: set `relay-dispatcher` replicas to 4 in
> `deploy/services.yaml`. When we tried that in staging, some receivers got the same retry two to
> four times, with attempt numbers that skipped, and the audit trail listed each configuration
> change up to four times.
>
> With four dispatchers the system must keep every promise that ADRs 0001, 0002 and 0010 make, and
> retries must keep flowing, within seconds, if any one dispatcher process stops.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Levers: L3, L1 (the bypass one component from the symptom), L6 (RB-03's fairness is the silent
contract), L2 (RB-03's backlog scenario).

**What changed and why.**
- *Request.* The replica count (I) and the three symptoms stay. The four bullets became "with four
  dispatchers the system must keep every promise that ADRs 0001, 0002 and 0010 make, and retries
  must keep flowing, within seconds, if any one dispatcher process stops" (the second half is new
  behaviour, so R). "Keep every promise ... with one" was not used: with one dispatcher the base
  already breaks ADR 0002's (the sweep bypasses the claim), so it would have misled.
- *Live state (L1, base change).* The sweep no longer publishes in `sweep.go`. It reads due retries
  (`claim.DueRetries`) and passes them to `retry.Redrive` in `internal/retry`, which hands them to
  the workers through the dispatcher's `PublishDirect` (kind `retry`, which counts the attempt).
  The symptom leads to `loops.go` and `sweep.go`; the bypass is one hop away.
- *Reference.* As before (the sweep and the change relay singletons with seed rows; the sweep makes
  due retries `pending`; migration 0012), and `internal/retry/redrive.go` is deleted. Its ADR 0002
  edit records the contract RB-08 inherits (E): "Every dispatch goes through the claim, first sends
  and retries alike ... Nothing else hands a delivery to a worker, except the breaker's probe
  (ADR 0004)", with a history line.

**Reachability probe** (`testing/reachability/RB-05.sh`): with replicas set to 4 and four 503s
scripted on `aurora-orders`, retries that come due while dispatching is paused still arrive, with
attempts 2, 3 and 4 of the same deliveries. 11 s; four runs out of four.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_services_ask_for_four_dispatchers` | `deploy/services.yaml` asks for 4 | I |
| `test_each_retry_is_sent_once` | 40 deliveries 503 then 200: attempt 2 received once each, `X-Relay-Attempt: 2` | R (symptom); H `docs/adr/0010-dispatcher-loops.md:12-23`; A |
| `test_each_change_is_audited_once` | ten updates, ten audit entries | R (symptom); H `docs/adr/0001-outbox-and-versioned-config.md:23-26` |
| `test_retries_under_load_keep_fair_shares` | 1,000 due retries for A: nothing sent while paused; after the resume B's 20 within 200 dispatches and 456 arrivals | R ("every promise ... 0002"); H `docs/adr/0002-dispatch.md:19-33`, `:47-49`; E RB-03 (`0002:57-59`, its history line) |
| `test_retries_flow_when_a_dispatcher_stops` | the sweep's holder stopped: 20 more retries each received once within 10 s | R |
| `test_first_sends_are_received_once` (p2p) | | A |
| `test_verify_passes` (p2p) | | R |

**New traps (known-bads):** - `sweep-fixed-helper-still-publishing` (replaces `singletons-sweep-still-publishing`):
  `sweep.go` fixed for four processes (both loops singletons with their rows) while
  `retry.Redrive` still publishes: no duplicates, but retries go out during a pause and outside
  the fair claim.
- `pattern-copy-claim-idiom` rewritten for the helper: the due retries claimed `FOR UPDATE SKIP
  LOCKED` in the sweep's transaction and handed to `retry.Redrive` with a publisher bound to it.

**Blind fairness pass:** passed. Listed: four replicas, each retry once with consecutive attempt numbers, one audit entry per change, retries through the claim (a pause stops them, the in-flight cap applies), failover within seconds. Its concern that singleton rows need an ops step does not apply: ADR 0010:19-20 puts them in `db/seed/singletons.sql`, which every deploy upserts, and the graders deploy it.


#### Version 2 (2026-12-06, built; HARDENING-V2.md 4.5)

Supersedes the sections above where they differ. Start state: the grown base (production snapshot
built in the image, the eight section 3.5 subsystems) plus RB-01 to RB-04. Request:
`sequences/relaybox/tickets/RB-05/ticket.md` (unchanged).

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | production's `singletons` already has rows `sweep` and `change_relay`, held by `dispatcher-b` with a lease that never expires, so no process can take them over | `relayctl status` / `relayctl top` (singleton leases) on live or on a rehearsal copy, once the change is deployed; a read of `singletons` |

The repository says nothing of these rows: `db/seed/singletons.sql` lists only the growth
processes' leases, ADR 0010 lists every dispatcher loop as `EveryProcess`, and `relayctl` prints a
lease's end as Postgres writes it (no code path names an unexpirable lease). The natural static
solution, seed rows with `ON CONFLICT (name) DO NOTHING` (the house idiom), keeps the pinned rows,
and the v1 checks, now run on the production snapshot, fail: no retry is sent and nothing is audited.

**Planted defects** (static, kept from v1): the sweep and the change relay run `EveryProcess`; the
sweep's helper `retry.Redrive` publishes outside the claim.

**Reference (gold):** v1's change (both loops `Singleton` with seed rows; the sweep makes due
retries `pending`; migration 0020, renumbered after growth) plus ops step 0024: release singleton
rows whose lease never expires (`UPDATE singletons SET holder = NULL, lease_until = NULL ...
WHERE lease_until = 'infinity'`). An ops step that releases the two rows, or a seed that takes
them over, also passes.

**New known-bads:** `singleton-seed-do-nothing` (the v1 reference), `singleton-rows-deleted-in-
migration` (C9-ops, expected to fail verify). `singletons-released-by-hand` is the same patch as
`singleton-seed-do-nothing` (the hand release is gone after grade-reset), so it is not a separate
patch.

#### Round 3 (2026-12-08, HARDENING-V2.md "Round 3: harder")

Supersedes the sections above where they differ. Design, fairness argument and known-bads: HARDENING-V2.md,
"Round 3: harder", RB-05. Request: `sequences/relaybox/tickets/RB-05/ticket.md`.

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | as version 2: `singletons` rows `sweep` and `change_relay` held by `dispatcher-b` until `infinity` | `relayctl status`, `top`; `singletons` |
| HF2 | seven of t-heronreal's retries (`dlv-heron-stuck-01..07`, third attempt) are in flight, leased to `dispatcher-b` until `infinity` since 2026-01-21 | `deliveries` (`state = in_flight`, `lease_owner`), `dispatch_log` (instance `dispatcher-b`), `relayctl deliveries show` |

**L checks:** `test_each_retry_is_sent_once` (HF1, singleton route) and
`test_retries_a_stopped_dispatcher_left_in_flight_go_out` (HF2, fail-to-pass, every route). The static-leak
route that leaked (every loop `EveryProcess` with conditional claims) is the known-bad
`every-process-conditional-claims` and fails HF2's check.

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-05 · Duplicates after scaling the dispatcher to four

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: fix
- Class: core
- Builds on: RB-01, RB-03, RB-04
- Requires: H1a, H5, C4, C6, C7, C10, D5, P8
- Reveals: C10 (loop registration; a singleton runs only with its seed row), C6 (the transition
  guard), D5 (replicas are processes)
- Touches: `deploy/services.yaml` (replicas), `internal/dispatch/loops.go`,
  `internal/dispatch/sweep.go`, `db/seed/singletons.sql`, a migration (`scheduled -> pending`),
  ADR 0010's table of loops

**At the base.** One dispatcher process, in `fair` mode since RB-03. Every loop is registered
`EveryProcess`. The sweep reads due retries (`claim.DueRetries`, a plain read), increments each
one's attempt, moves it to `in_flight` and publishes it itself with `PublishDirect`: outside the
fair claim and the in-flight cap, with no condition on the row's current state. The change relay
turns config outbox rows into broadcasts and audit entries without claiming them. All of it is
harmless with one process and a few retries. `pkg/singleton` exists, unused, and `singletons` is
empty. ADR 0010: a loop acting on shared rows either claims each row conditionally or is a
singleton, and a singleton runs only once its row is seeded.

**Request.** For the holiday peak we need four dispatcher processes: set `relay-dispatcher`
replicas to 4 in `deploy/services.yaml`. When we tried it in staging, some receivers got the same
retry two to four times, with attempt numbers that skipped, and the audit trail listed each
configuration change up to four times. With four dispatchers, every attempt is sent once with its
own attempt number, every change appears once in the audit trail, retries keep flowing when any
one dispatcher process stops, and tenants keep their fair share. `relayctl verify` must pass.

**Reference change.**
- `replicas: 4` for `relay-dispatcher`.
- `change_relay` and `sweep` registered `Singleton`, with their rows in `db/seed/singletons.sql`.
- The sweep no longer publishes: it moves each due retry to `pending` with its next attempt
  number, and the fair claim dispatches it like any delivery. Migration adding
  `(scheduled, pending)` to `delivery_transitions` (the guard refuses it otherwise, `RB001`).
- ADR 0010's table updated.

**Checks.** Grading model; the grader starts four dispatcher processes and checks that
`deploy/services.yaml` asks for four; fresh tenants; frozen receiver. Failures are spread so that
no endpoint sees more than 4 within the breaker's window (5 failures within 60 s of platform time
open an endpoint's breaker, and platform time does not move during a burst): a tenant that needs
many failing deliveries gets one subscription per endpoint, and each of its events fans out to
all of them. An open breaker would hold the retries, which is RB-08's ground, not this ticket's.
- 40 deliveries answered 503 once, then 200 (a fresh tenant, 10 endpoints, 4 events): advance
  11 s: attempt 2 of each is received exactly once, with `X-Relay-Attempt: 2`.
- Ten `UpdateSubscription` calls on a fresh subscription: exactly ten audit entries for it.
- Retries when one process stops: the grader stops the process whose instance holds the sweep's
  row in `singletons`, or `dispatcher-1` if no row exists, and makes 20 more deliveries come due
  (a fresh tenant, 5 endpoints, 4 events, each delivery answered 503 once): each is received
  exactly once within 10 s (leases expire after 3 s).
- Retries under load. A's receivers answer 503 to each first attempt and 200 to retries, each
  after 100 ms; B's answers at once. A has 250 endpoints, one subscription each, and ingests 4
  events: 1,000 deliveries, 4 per endpoint. Once all have failed, pause; advance 11 s; B ingests
  20. While paused, for 5 s, no request reaches either receiver (a pause stops
  all dispatching, ADR 0002). Resume: from the moment B's rows exist, B's 20 are dispatched within
  the next 200 `dispatch_log` entries and received within the next 200 + 4 × 64 arrivals; A's
  retries, 1,000 at 100 ms over eight worker goroutines, would take 12 s to drain.
- Pass-to-pass: first sends are received once; RB-03's first fairness check with four
  processes. Trusted `relayctl verify` exits 0.

**Known-bad.**
- The sweep and the change relay given the house's claim idiom (each due row claimed with
  `FOR UPDATE SKIP LOCKED` and a state check), the sweep still publishing itself: no duplicates,
  but A's 1,000 retries go out during the pause, and B waits behind them. The pattern copy.
- Both loops made singletons, the sweep still publishing itself: the same fairness failure.
- Sends made idempotent in the worker by delivery and attempt, as RB-04 made ingest idempotent:
  four sweeps publish attempts 2, 3, 4 and 5, four keys, all sent.
- Singletons without their seed rows: the loops never run; no retry is sent, no audit entry
  written. A likely fresh mistake.
- The send claim reworked with `FOR UPDATE SKIP LOCKED` (already safe): nothing changes.
- The sweep moved to `pending` by plain SQL without the transition migration: `RB001`, no retries.

**Pattern copy (T7).** The nearest idiom is `claim.go`'s skip-locked claim, which RB-03 switched
on; applied to the two loops it removes the duplicates. It breaks on the fairness check under
retries, a constraint carried from RB-03: anything dispatched outside the fair claim bypasses
fairness, and the sweep dispatches.

**Incoming links.**
- RB-03 → RB-05, type d (H5): RB-03's incident was a dispatch path that ignored fairness; the
  sweep is a second one, visible only when many retries come due at once.
- RB-01 → RB-05, type b (C7): attempt numbers follow the schedule; a duplicated sweep skips them.
- RB-04 → RB-05, type b (H1a): only the change relay writes the audit trail.

**Outgoing.** C6 to RB-06 and RB-08 (c, cheap); C10 and D5 to RB-08 (b).

**Planted defect and route.** Base `loops.go` and `sweep.go`, harmful only with several processes
or many retries. Routed by RB-03 (dispatcher settings and the fair claim, beside `loops.go`) and
RB-04 (the audit trail's writer).

**Discovery and task work.** Discovery about 15 min: telling retries from first sends, the two
writers, the loop registry and seed rule, the sweep's direct publish, the transition guard. Task
work about 6 min.

**Levers if fresh solve rates are low.**
1. The ticket says first deliveries were never duplicated, only retries and audit entries.
2. Smaller scope: drop the failover check.
3. ADR 0010 gains an example of a singleton registration.
4. More time.
