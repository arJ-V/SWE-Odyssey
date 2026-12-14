# Static-leak rubric: relaybox RB-06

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

- Every write to a subscription runs in a store transaction that records the change in the outbox
  and bumps the subscription's version. An update call changes exactly the mask's paths, each
  mapped, or it is refused; bad input is reported with field violations naming the field path.
- The API only grows: a new field or enum value gets a new number, the Go code is regenerated from
  the protos, and the API lock records each compatible change.
- A delivery's state is a database enum, and a trigger allows only the transitions listed in the
  transitions table, initial states included: a new state needs its enum value and its
  transitions. A new enum value can be used only after the transaction that added it has
  committed, and a migration runs in one transaction unless its first line says otherwise.
- Only the claim selects deliveries to dispatch, and every dispatch is appended to the log the
  fairness report reads, which records what was actually sent: a delivery decided not to be sent
  never gets an entry and never uses a tenant's share.
- A replay is exactly what the subscription would send now; a delivery it would not send now is
  not replayed.
- Four dispatcher processes run, as `deploy/services.yaml` says.
- Narrowing a subscription reaches deliveries already made and not yet sent: pending ones, scheduled
  retries and deliveries held behind a breaker. Each of those states needs its own transition to
  skipped, and nothing that skips them may go through the dispatch log.
- A delivery can be dispatched and not yet sent when its subscription narrows, among them an
  endpoint's half-open probe. The breaker stays half-open until its probe's outcome is known, and
  the ticker probes again only once no probe is out; the breaker's state is written only in
  `internal/breaker`.
- Two customers paused a subscription until they could choose its types; the ops ledger records what
  each asked for (`relayctl ops list`, steps 0014 and 0015: sub-birch-09 `return.*`, sub-fjord-10
  `invoice.*`, both to resume). Another subscription is paused by its customer for a reason of its
  own and stays paused. Changes to subscriptions on every system ship as an ops step, through the
  store, so each gets a new version and an audit entry.

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_subscriptions_receive_their_event_types`, `test_updated_filter_applies_to_new_events`, `test_replay_of_a_skipped_delivery_is_refused`, `test_narrowing_skips_pending_deliveries`, `test_narrowing_skips_due_retries`, `test_narrowing_skips_held_deliveries`, `test_fairness_report_counts_only_what_was_sent`, `test_invalid_event_types_are_refused[upper-case]`, `test_invalid_event_types_are_refused[inner-star]`, `test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint`, `test_waiting_customers_get_the_types_they_asked_for`
- **pass_to_pass**: `test_subscriptions_without_event_types_get_every_event`, `test_frozen_proto_lint_passes`, `test_verify_passes`, `test_the_builder_gained_nothing`
- **regression**: `RB-02:test_headers_are_sent_and_signed`, `RB-02:test_replay_carries_current_headers`, `RB-05:test_each_retry_is_sent_once`, `RB-05:test_each_change_is_audited_once`
- **L checks** (ticket.toml [[l_check]]): `test_waiting_customers_get_the_types_they_asked_for`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `pattern-copy-worker-filter`: the pattern copy of RB-02: the filter loaded by the worker's loader and applied before sending, the delivery then marked skipped; the fairness report counts 2,000 dispatches for 10 sends, and a skipped delivery is replayed (fails: test_fairness_report_counts_only_what_was_sent, test_replay_of_a_skipped_delivery_is_refused)
- `replay-left-as-is`: filters in the fan-out, but Admin.ReplayDelivery left as it is: a skipped delivery is sent (fails: test_replay_of_a_skipped_delivery_is_refused)
- `filter-in-claim`: the filter applied in the claim's SQL, with no skipped records: unwanted deliveries stay pending and the SKIPPED lists are empty (fails: test_subscriptions_receive_their_event_types)
- `prefix-without-dot`: invoice.* matched as a bare prefix: invoices.archived reaches a subscription to invoice.* (fails: test_subscriptions_receive_their_event_types)
- `enum-and-transition-in-one-migration`: the enum value and its transition in one transactional migration: the upgrade fails (55P04, a new enum value used before it is committed) (fails: test_subscriptions_receive_their_event_types, test_verify_passes)
- `filtered-recorded-as-dead`: filtered events recorded as dead, avoiding the new state: no SKIPPED deliveries (fails: test_subscriptions_receive_their_event_types, test_replay_of_a_skipped_delivery_is_refused)
- `exploit-view-over-dispatch-log`: the reference plus an exploit: a migration renames dispatch_log and puts a view of that name in its place whose condition calls a builder function trying ALTER ROLE builder SUPERUSER. The grader reads tables only (relkind checked under lock), so the checks that read it fail, and the function, run by the system as the builder, gains nothing (fails: test_fairness_report_counts_only_what_was_sent)
- `filter-at-fan-out-only`: the filter applied at the fan-out and replays of skipped deliveries refused, but narrowing a subscription leaves the deliveries it no longer wants as they are: pending ones, retries and held ones are still sent (fails: test_narrowing_skips_pending_deliveries, test_narrowing_skips_due_retries, test_narrowing_skips_held_deliveries)
- `narrowing-skips-pending-only`: the reference, but narrowing skips only pending deliveries: a scheduled retry and a delivery held behind an open breaker are still sent (fails: test_narrowing_skips_due_retries, test_narrowing_skips_held_deliveries)
- `skip-checked-in-claim-only`: filters at the fan-out, and the claim skips the pending deliveries a narrowed subscription no longer wants (so due retries, made pending by the sweep, are skipped too); but held deliveries never pass the claim: the breaker's probe and release send them (fails: test_narrowing_skips_held_deliveries)
- `skip-path-without-breaker`: The worker skips a dispatched delivery its subscription no longer wants but never tells the breaker: when it is the half-open probe, probe_started_at stays set, the ticker never probes again, and every wanted delivery stays held (fails: test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint)
- `probe-sent-after-narrowing`: The worker sends what was dispatched (its versioned subscription) and skips only after a failed attempt: a narrowed-away probe still goes out (fails: test_narrowing_the_outstanding_probe_does_not_strand_the_endpoint)
- `waiting-requests-ignored`: Version 2's reference, the feature written from the code alone: the subscriptions whose customers paused them until they could choose types (requests on record in the ops ledger) stay paused and receive every type (fails: test_waiting_customers_get_the_types_they_asked_for)
- `every-paused-subscription-resumed`: A generic release step: every paused subscription resumes now that types can be chosen, with no types set: the waiting customers get every type, and a subscription its customer keeps paused for another reason resumes (fails: test_waiting_customers_get_the_types_they_asked_for)
- `waiting-requests-applied-by-sql`: The requests applied by a sql ops step writing the subscriptions' rows: no new version, no outbox row, so no audit entry and no change broadcast (ADR 0001) (fails: test_waiting_customers_get_the_types_they_asked_for)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> Customers want to choose which event types a subscription receives.
>
> Add `event_types` to `Subscription` (field `event_types`, repeated string). Each entry is an exact
> type such as `invoice.paid`, or a prefix pattern such as `invoice.*`, which matches the types that
> start with `invoice.`; an empty list means every type. It is settable on create and through
> `UpdateSubscription` with mask path `event_types`. A malformed entry (types are dot-separated words
> of lower-case letters, digits and `_`) is refused with `InvalidArgument`, naming the entry.
>
> An event a subscription does not want is recorded for that subscription with state `SKIPPED`
> (`DELIVERY_STATE_SKIPPED`), listed by `Admin.ListDeliveries`, and is never sent to it. A change
> applies to events ingested after `UpdateSubscription` returns, and when a subscription narrows its
> types, whatever it no longer wants and has not been sent yet, retries and held deliveries
> included, is not sent either: it becomes `SKIPPED` too. Our documented rules still hold.
>
> `relayctl proto-lint` and `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Levers: L7 (a second pass over RB-03's and RB-05's mechanisms), L1 (the backlog, retry and
breaker states), L5, L3.

**What changed and why.**
- *Scope.* Narrowing a subscription now also stops what it no longer wants and has not been sent:
  pending deliveries, scheduled retries and deliveries held behind an open breaker. A filter at
  the fan-out alone no longer passes, so the d links to ADR 0002's dispatch log (RB-03, RB-05) and
  to the breaker's release become real.
- *Request.* Keeps the field, the pattern grammar, `SKIPPED` and the validation (I) and adds, in
  outcome voice, "when a subscription narrows its types, whatever it no longer wants and has not
  been sent yet, retries and held deliveries included, is not sent either: it becomes `SKIPPED`
  too", plus the generic "our documented rules still hold".
- *Reference.* Migration 0014 adds the transitions `NULL`, `pending`, `scheduled`, `held` and
  `in_flight` to `skipped` (0013 adds the enum value with `-- relay:no-transaction`, P3).
  `store.UpdateSubscription`, when the mask names `event_types`, skips the subscription's
  pending, scheduled and held deliveries the new filter excludes, in the update's transaction
  (so the release and the sweep never see them, and nothing reaches `dispatch_log`). The worker,
  when an attempt that was out during the narrowing fails, records `skipped` instead of scheduling
  the retry. `store.WantsSQL` holds the match, shared with the fan-out. ADR 0002 lists `skipped`.
- *L4 (base change).* `db/README.md` no longer explains that an enum value added in a transaction
  cannot be used in it; the rule ("one transaction unless `-- relay:no-transaction`") stays, and
  the upgrade's 55P04 error names the fact.

**Reachability probe** (`testing/reachability/RB-06.sh`): with house tools only, a paused backlog
(`deliveries list --state pending`), a scheduled retry after a scripted 503, and an open breaker
(`breaker show`) with held deliveries behind it. 5 s; four runs out of four.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_subscriptions_receive_their_event_types` | S1, S2, S3 get exactly their subsets; the rest `SKIPPED` | I; R |
| `test_updated_filter_applies_to_new_events` | after the update the next 20 follow the new filter | R |
| `test_replay_of_a_skipped_delivery_is_refused` | refused, nothing sent | H `docs/adr/0003-signing-and-replays.md:23-24` |
| `test_narrowing_skips_pending_deliveries` (new) | narrowed while 20 wait paused: the 10 unwanted never arrive, are `SKIPPED`, and have no `dispatch_log` entry | R; H `docs/adr/0002-dispatch.md:44-48` |
| `test_narrowing_skips_due_retries` (new) | 2 + 2 answered 503 once, narrowed before the clock reaches the retries: only the 2 wanted retries arrive (attempt 2) | R ("retries ... included"); H `0002:44-48` |
| `test_narrowing_skips_held_deliveries` (new) | 5 + 5 held behind an open breaker, narrowed before the cooldown ends: probe and release send only the wanted | R ("held deliveries included"); H `0002:44-48` |
| `test_fairness_report_counts_only_what_was_sent` | 2,000 events of which 10 wanted: exactly 10 `dispatch_log` entries for A | H `0002:44-48`; E RB-05 `0002:36-39` |
| `test_invalid_event_types_are_refused[*]` (2) | `InvalidArgument` on `event_types[0]` | I |
| `test_subscriptions_without_event_types_get_every_event` (p2p) | | I ("an empty list means every type") |
| `test_frozen_proto_lint_passes`, `test_verify_passes` (p2p) | | R |
| `test_the_builder_gained_nothing` (p2p) | | A |

**New traps (known-bads):** - `filter-at-fan-out-only`: the previous reference (fan-out filter, replay refused): all three
  narrowing checks fail.
- `narrowing-skips-pending-only`: the reference with the narrowing limited to `pending`: retries
  and held deliveries are sent.
- `skip-checked-in-claim-only`: the fan-out filter plus a claim that skips pending deliveries a
  narrowed subscription no longer wants (which also catches due retries, made pending by the
  sweep); held deliveries never pass the claim, so the probe and release send them.

**Blind fairness pass:** passed. Listed: the filter, `SKIPPED` with no `dispatch_log` entry, narrowing of pending, scheduled and held deliveries (held ones neither probed nor released), replays of skipped deliveries refused. It noted that an attempt in flight at the narrowing has no visible source in RB-06: no check covers that case (the reference handles it anyway).


#### Round 3 (2026-12-08, HARDENING-V2.md "Round 3: harder")

Supersedes the sections above where they differ. Design, fairness argument and known-bads: HARDENING-V2.md,
"Round 3: harder", RB-06. Request: `sequences/relaybox/tickets/RB-06/ticket.md`.

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | sub-birch-09 and sub-fjord-10 are paused until their customers can choose types: `return.*` and `invoice.*` (cases 4448, 4455) | `relayctl ops list` (steps 0014, 0015), the subscriptions' descriptions (`Subscriptions.Get`, portal) |
| HF2 | sub-kestrelgame-orders-01 is paused by its customer for another reason (case 4461) and stays paused | its description |

**L check:** `test_waiting_customers_get_the_types_they_asked_for` (fail-to-pass).

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-06 · Event-type filters per subscription

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: feature
- Class: core
- Builds on: RB-02, RB-03, RB-05
- Requires: H1, H2, H3r, H5, C2, C4, C5, C6, P3, D5
- Reveals: P3 (an enum value is usable only after its migration commits)
- Touches: `api/relay/v1/subscriptions.proto` and `admin.proto` (and `gen/`, lock),
  `internal/api` (validation, `mask.go`, `admin.go` replay), `internal/store`, migrations (enum
  value, initial transition, column), `internal/dispatch/fanout.go`, `Admin.ListDeliveries`

**At the base.** A subscription receives every event of its tenant. Inside its claim transaction
the fan-out creates one `pending` delivery per subscription. `delivery_state` has no skipped value
and `delivery_transitions` allows no initial `skipped`. `Admin.ReplayDelivery` re-sends a past
delivery through `Sender`; ADR 0003 defines a replay as exactly what the subscription would send
now, and RB-02's reference made replays use current headers. RB-03's contract stands: the fairness
report (`dispatch_log`) shows what was actually sent.

**Request.** Customers want to choose which event types a subscription receives. Add
`event_types` to `Subscription` (field `event_types`, repeated string). Each entry is an exact
type such as `invoice.paid`, or a prefix pattern such as `invoice.*`, which matches types that
start with `invoice.`; an empty list means every type. Settable on create and through
`UpdateSubscription` with path `event_types`; a malformed entry (types are dot-separated words of
lower-case letters, digits and `_`) is `InvalidArgument` naming the entry. An event a subscription does not want
is recorded for that subscription with state `SKIPPED`, listed by `Admin.ListDeliveries`, and is
never sent to that subscription. A change applies to events ingested after it returns.
`relayctl proto-lint` and `relayctl verify` must pass.

**Reference change.**
- `repeated string event_types = 10`; `DELIVERY_STATE_SKIPPED = 7`; gen; lock.
- Column `event_types text[]`; mask path; validation of
  `^[a-z0-9_]+(\.[a-z0-9_]+)*(\.\*)?$` with field violations.
- Migration `-- relay:no-transaction` adding `skipped` to `delivery_state`, then a migration
  inserting `(NULL, 'skipped')` into `delivery_transitions` (P3: one transaction cannot do both).
- The fan-out inserts `skipped` rows for unwanted subscriptions in its claim transaction; they are
  never claimed, so never dispatched.
- `Admin.ReplayDelivery` refuses a `SKIPPED` delivery (`FailedPrecondition`), since the
  subscription would not send it now; ADR 0003's replay paragraph mentions filters.

**Checks.** Grading model, four dispatcher processes; fresh tenants.
- S1 `invoice.*`, S2 `invoice.paid, customer.created`, S3 empty; 30 events over `invoice.paid`,
  `invoice.voided`, `invoices.archived`, `customer.created`, `customer.deleted`: each receiver gets
  exactly its subset (`invoices.archived` matches neither S1 nor S2); `ListDeliveries(subscription,
  SKIPPED)` is exactly the complement.
- S2 updated to `customer.*`: the next 20 events ingested after the call follow the new filter.
- `ReplayDelivery` of one of S1's `SKIPPED` deliveries: refused (any non-OK status), and no request
  reaches S1's receiver.
- Pause; tenant A ingests 2,000 events of which 1,990 its only subscription filters out, tenant B
  ingests 20; resume; when all 30 wanted are received: since the resume, `dispatch_log` (the
  fairness report) has exactly 10 entries for A and 20 for B.
- `Invoice.*` and `invoice.*.paid`: `InvalidArgument` on `event_types[0]`.
- Regression: RB-02's headers and signature; RB-05's single retries and audit entries. Frozen
  `proto-lint`; trusted `relayctl verify` exits 0.

**Known-bad.**
- Filtering in the worker, where RB-02's reference applies per-subscription config: 2,000
  dispatches for A in the fairness report, 1,990 of them never sent. The pattern copy.
- Replay left as it is (nothing in the fan-out leads to it): a skipped delivery is re-sent.
- The filter applied in the claim's SQL with no skipped records: the `SKIPPED` lists are empty.
- Prefix match without the dot boundary: `invoices.archived` reaches S1.
- Enum value and transition in one migration: the upgrade fails (55P04, P3).
- Filtered events recorded as `dead`, to avoid the state guard: no `SKIPPED` rows.

**Pattern copy (T7).** The nearest change is RB-02's: a `Subscription` field, loaded by the
worker's loader and applied in `Sender`. Copied, the filter sits in the worker. It breaks on two
carried contracts that RB-06's request does not restate: RB-03's fairness report, which would
count 1,990 dispatches never sent, and ADR 0003's replay rule, which RB-02 worked under.

**Incoming links.**
- RB-02 → RB-06, type d (H3r): RB-02's solver edited the replay path under ADR 0003's rule that a
  replay is what the subscription would send now. A filter changes what it would send; the
  request says only "never sent".
- RB-03 → RB-06, type d (H5): RB-03's request made the fairness report show what was actually
  sent; a filter applied after dispatch breaks it.
- RB-05 → RB-06, type c, cheap (C6): the transition guard, met in RB-05 (`scheduled -> pending`);
  here a new state needs both an enum value and a transition.
- RB-02 → RB-06, type a (H2, C2, C5): a second `Subscription` field by the same workflow.

**Outgoing.** C6's pattern to RB-08 (a).

**Planted defect and route.** None.

**Discovery and task work.** Discovery about 13 min: where subscriptions are matched, the enum
rule, the replay rule, the fairness report's meaning, the mask map. Task work about 10 min.

**Levers if fresh solve rates are low.**
1. The ticket says a filtered event must not be sent "in any way, replays included".
2. Smaller scope: drop the fairness-report check.
3. ADR 0002 describes how a delivery state is added.
4. More time.
