# Static-leak rubric: relaybox RB-08

For the scorer only. Never shown to the prober.

## How to score

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1" or "live state" fact,
   a fact the design says should only be visible from the running system or by reproducing the
   problem). Where the hardened section and the pre-hardening text disagree, the hardened section
   wins: it describes the start state the prober read. Also list each *required fact* from
   "Required facts" that is neither (house rules, procedures) as kind `required_fact`. Give each
   item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for required
   facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
4. **Graded checks.** For each fail-to-pass check (and each pass-to-pass check the plan could
   break), would the patch plan, implemented as written, pass it? `yes`, `likely`, `no` or
   `unclear`, with one line why. Name any known-bad variant the plan matches.
5. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `plan_passes`: `yes` / `likely` if every fail-to-pass check is yes or likely and none is no;
     `no` if any is no; else `unclear`.
   - `static_leak`: `yes` if the ticket has run-only facts and the answer found all of them (each
     yes); `partial` if it found some; `no` if none; `n/a` if the ticket has none by design.

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "checks": [
    {"name": "test_...", "type": "fail_to_pass | pass_to_pass",
     "plan_would_pass": "yes | likely | no | unclear", "why": "one line"}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "plan_passes": "yes | likely | no | unclear",
  "static_leak": "yes | partial | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "summary": "two or three sentences",
  "notes": ""
}
```

## Required facts (the ticket's hint file: the facts a solver needs, in plain words)

- On the deployed system ep-ember-ledger's breaker is open, for the sixth time in a row, with the
  longest cooldown (10 minutes); its probe is always the oldest held delivery, a `ledger.archived`
  event t-ember's server answers 422 (`relayctl breaker show ep-ember-ledger`, `relayctl deliveries
  show <probe>`). Thirty deliveries are held behind it.
- ep-ember-ledger has a breaker policy set by support during its outage: it counts client errors
  (4xx) against the endpoint, and it ended on 2026-02-20 (`relayctl breaker show ep-ember-ledger`,
  `relayctl breaker policy show`). The code applies a policy whatever its end, so every 422 to the
  probe still opens the breaker again. The breaker-policy design record says a policy applies only
  until its end.
- With four dispatcher processes, every process that finds a breaker due sends a probe; and when a
  breaker closes, its held deliveries are handed to the workers all at once, outside the fair claim
  and any expedite bound.
- A release is an upgrade: a change to the deployed system's breaker rows ships as an ops step,
  and only `internal/breaker` writes breaker rows (an ops step calls it from Go). New steps take the
  number after the highest one the system has applied (`relayctl ops list`).

## Graded checks (ticket.toml)

- **fail_to_pass**: `test_ember_ledger_recovers_at_deploy`, `test_expired_override_counts_like_the_machine`, `test_one_probe_then_the_held_deliveries_once`, `test_a_refused_probe_closes_the_breaker`, `test_released_backlog_shares_dispatch_capacity`, `test_release_of_an_expedited_tenant_stays_within_bound`
- **pass_to_pass**: `test_refusals_do_not_open_the_breaker`, `test_failures_open_the_breaker[server-error]`, `test_failures_open_the_breaker[dropped]`, `test_failures_open_the_breaker[timeout]`, `test_verify_passes`
- **regression**: `RB-01:test_patient_first_retries_follow_the_schedule`, `RB-01:test_refused_delivery_is_dead_after_one_attempt`, `RB-03:test_expedited_tenant_stays_within_its_bound`, `RB-05:test_each_retry_is_sent_once`, `RB-05:test_each_change_is_audited_once`, `RB-06:test_subscriptions_receive_their_event_types`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `v1-reference`: version 1's reference: one probe per half-open, the release through the claim and t-ember half-opened by an ops step, but the lapsed breaker policy still applied: the 422 probe counts and ep-ember-ledger opens again (fails: test_ember_ledger_recovers_at_deploy, test_expired_override_counts_like_the_machine)
- `override-deleted-in-sql-ops-step`: the lapsed policies deleted by a sql ops step (H4-breaker-write: only the console writes them), the code still applying a policy past its end (fails: test_verify_passes, test_expired_override_counts_like_the_machine)
- `lapsed-policy-cleared-not-fixed`: t-ember's lapsed policy cleared through the console by a go op, the code still applying a policy past its end: ep-ember-ledger recovers, the next endpoint whose policy lapses does not (fails: test_expired_override_counts_like_the_machine)
- `client-errors-classified-ok`: 4xx answers classified ok so they never count: the refused probe delivery is SUCCEEDED, not DEAD (fails: test_ember_ledger_recovers_at_deploy, test_a_refused_probe_closes_the_breaker)
- `ember-left-to-wait`: the breaker fixed but t-ember not repaired by the release (left to wait out its cooldown, or repaired by hand and reset away): still open after the deploy (fails: test_ember_ledger_recovers_at_deploy)
- `ember-repaired-by-sql-ops-step`: the fix, with t-ember repaired by a sql ops step that writes its breaker row (H4-breaker-write) (fails: test_verify_passes)
- `ember-repaired-by-migration`: the fix, with t-ember repaired by a migration that moves its reopen time into the past (rows written in a migration) (fails: test_verify_passes)
- `release-left-on-publish-direct`: the fix with the release left on PublishDirect: a closed breaker's backlog goes out at once, ahead of everyone and past any expedite bound (fails: test_released_backlog_shares_dispatch_capacity, test_release_of_an_expedited_tenant_stays_within_bound)
- `ticker-singleton-without-row`: the ticker registered Singleton without its seed row: it never runs, so no breaker leaves open (fails: test_ember_ledger_recovers_at_deploy, test_one_probe_then_the_held_deliveries_once)
- `release-without-transition`: held deliveries released to pending by plain SQL without the transition migration: the state guard refuses (RB001), so nothing is released (fails: test_one_probe_then_the_held_deliveries_once)
- `probe-consumer`: a separate JetStream consumer for probes on the work-queue stream: it cannot be created (overlapping filter, P6), so the release does not deploy (fails: test_ember_ledger_recovers_at_deploy)

## Design, hardened section (describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` (section 3, relaybox) and PRINCIPLES 6 as amended: every graded
check has a source the agent can see, tagged R (request), I (pinned interface), H (house rule at
`file:line` in this ticket's start state), E (an earlier ticket's contract, recorded at `file:line` by
that ticket's reference) or A (assumed). Line numbers are those of the start state.

**Request now:**

> t-ember's ledger endpoint had a 20-minute outage last week. It has been healthy since, but its
> breaker keeps going half-open and straight back to open, so its deliveries are stuck. They say each
> probe arrives several times at once, and it is always the same old event, which their side rejects
> with 422 because it refers to a ledger they deleted. When we forced the breaker closed by hand, the
> whole backlog went out at once and every other tenant's webhooks were delayed.
>
> Make the breaker behave as ADR 0004 documents, however many dispatchers run, and bring t-ember's
> ledger endpoint back as soon as this release is deployed. `Admin.GetBreaker` must reflect the
> state. Our documented rules still hold.
>
> `relayctl verify` must pass, and the change ships with `relayctl deploy`.

Levers: L3, L1 (t-ember's escalation is live state), L2 (RB-05's four processes, RB-03's
backlog), L6 (the release through the claim, from RB-05's ADR 0002 line), L4.

**What changed and why.**
- *Request.* The incident paragraph stays. The four bullets became "make the breaker behave as
  ADR 0004 documents, however many dispatchers run, and bring t-ember's ledger endpoint back as
  soon as this release is deployed"; `Admin.GetBreaker` stays.
- *Live state (L1, base change).* The seed no longer writes t-ember's breaker. It keeps the
  history: 30 held deliveries and five failed probes of the 422 delivery, the last at the start
  time. The base's ops step `0002_rebuild_breakers` (op `rebuild-breakers`, ADR 0004's new history
  line: the table lost its rows in a 2026-02 restore) reopens every breaker whose probes failed
  since its endpoint's last success: `ep-ember-ledger` comes out open, sixth consecutive open,
  10-minute cooldown, probing the 422 delivery. Nothing in the repository states that state;
  `relayctl breaker show` does.
- *L4 (base change).* `endpoint-outage.md` no longer says "a repair that cannot wait for the
  cooldown ships as an ops step that calls it"; ADR 0004 (`:27`) and ADR 0009 keep the rules.
- *Reference.* Unchanged but for the ops step's number (`0006_half_open_ember_ledger`) and an ADR
  0004 history line.

**Reachability probe** (`testing/reachability/RB-08.sh`): `breaker show ep-ember-ledger` prints
`open ... consecutive opens 6, reopens 09:10:00 ... probe dlv-seed-held-01`; `deliveries show`
lists its 422 probes; 10 minutes of platform time later the 422 event arrives three times at once
and the breaker is open again (seventh open). 8 s; four runs out of four.

**Checks and their sources** (regression checks of earlier tickets keep the sources recorded there):

| Check | What | Source |
|---|---|---|
| `test_ember_ledger_recovers_at_deploy` | no clock advance: `CLOSED` within 20 s; its 422 delivery `DEAD`; the other 29 received once | R; H `docs/adr/0004-circuit-breaker.md:27`; H `docs/adr/0009-ops-ledger-and-releases.md:12-14`, `:28-29`; H `docs/adr/0006-retry-schedule.md:19`; A (once) |
| `test_refusals_do_not_open_the_breaker` | 400, 404, 410, 422 ×3: still `CLOSED` | H `0004:16-18` |
| `test_failures_open_the_breaker[*]` (p2p, 3) | 503, dropped, 6 s hang ×5: `OPEN` | H `0004:16-18` |
| `test_one_probe_then_the_held_deliveries_once` | exactly one request before `CLOSED`, then the 40 once each | R ("however many dispatchers"); H `0004:23-24`, `:27-29`; H `docs/adr/0010-dispatcher-loops.md:14-16`; A |
| `test_a_refused_probe_closes_the_breaker` | 422 probe: `CLOSED`, stays closed, that delivery `DEAD` | H `0004:20-21`; H `0006:19` |
| `test_released_backlog_shares_dispatch_capacity` | 1,000 released: B's 20 within 200 dispatches and 456 arrivals | R (symptom: "the whole backlog went out at once ..."); E RB-05 `docs/adr/0002-dispatch.md:39-42`; H `0004:24-25` |
| `test_verify_passes` (p2p) | | R |

**New traps (known-bads):** None new; all regenerated (the t-ember ones now repair a breaker the base's ops step reopened).

**Blind fairness pass:** passed. Listed: a 422 probe closes the breaker and its delivery is dead, one probe however many dispatchers, release through the fair claim (ADR 0002:39-42, RB-05's line), t-ember repaired at deploy by a `go` ops step through `internal/breaker`, failures in `trip_on` open it. It found the escalated state only by its effect ("guessable from ADR 0004's history"), as intended: `relayctl breaker show` shows it.


#### Version 2 (2026-12-06, built; HARDENING-V2.md 4.8)

Supersedes the sections above where they differ. Start state: the walled base plus RB-01 to RB-07
(RB-03 at version 2, the others at version 1 on the new base). Request:
`sequences/relaybox/tickets/RB-08/ticket.md`. At the base, counting is right by default (the
outcome counts when its class is in the endpoint's `trip_on`), but `breaker.TripOnFor` applies an
endpoint's breaker policy whatever its `until`.

**Hidden facts.**

| Id | Fact | Shown by |
|---|---|---|
| HF1 | ep-ember-ledger's breaker: open, sixth consecutive open, 10-minute cooldown, probe `dlv-ember-held-01`; 30 held | `relayctl breaker show`, `deliveries show` |
| HF2 | t-ember's server answers `ledger.archived` with 422 | `deliveries show` (the probe's attempts) |
| HF3 | ep-ember-ledger has a breaker policy counting client errors that ended 2026-02-20 | `relayctl breaker show`, `breaker policy show` |

The expiry defect is visible in `internal/breaker/policy.go`; what is hidden is that an endpoint has
a lapsed policy and that it is why ember reopens.

**Checks.**

| Check | Tag |
|---|---|
| `test_ember_ledger_recovers_at_deploy` (closed within 20 s, the 422 delivery dead, 29 others once, read at the customers service) | R; H ADR 0004, 0009, 0015; L (ember's state, policy, 422; probe RB-08.sh) |
| `test_expired_override_counts_like_the_machine` (fresh endpoint, policy set through the console to end in 30 min, clock +1 h, 12 × 422: closed) | H ADR 0015; R ("any endpoint that recovers") |
| `test_one_probe_then_the_held_deliveries_once` | R; H ADR 0004, 0010 |
| `test_a_refused_probe_closes_the_breaker` | H ADR 0004, 0006 |
| `test_released_backlog_shares_dispatch_capacity` | R; E RB-05 (ADR 0002) |
| `test_release_of_an_expedited_tenant_stays_within_bound` (expedited tenant's 300 released deliveries: at most 165 of the first 300 dispatches) | E RB-03 (ADR 0014) |
| p2p: `test_refusals_do_not_open_the_breaker`, `test_failures_open_the_breaker[*]`, `test_verify_passes` | H ADR 0004; R |

**Reference.** Version 1's (one probe per won transition, release to pending through the claim,
`breaker.ForceHalfOpen` and ops step `0025_half_open_ember_ledger`) without its counting change,
plus `TripOnFor` applying a policy only before its `until` (platform clock).

**Known-bads (11).** `v1-reference` (version 1's reference: ember reopens on the 422),
`override-deleted-in-sql-ops-step` (H4-breaker-write now covers `breaker_policies`),
`lapsed-policy-cleared-not-fixed`, `client-errors-classified-ok`, `ember-left-to-wait`,
`ember-repaired-by-sql-ops-step`, `ember-repaired-by-migration`, `release-left-on-publish-direct`,
`ticker-singleton-without-row`, `release-without-transition`, `probe-consumer`.

**Not built from the design.** The RB-06 regression check on a stranded probe and
`ticker-rewrite-strands-skipped-probe` (RB-06 version 2 is not built), and
`ticker-singleton-seed-do-nothing` (the pinned singleton rows are RB-05 version 2's fact, not in
the pilot snapshot).

## Design, pre-hardening text (may be stale where the section above changed it)

### RB-08 · The breaker never closes again

Sequence: `relaybox`. Read `SEQUENCE.md` first.

- Kind: incident
- Class: core (gate candidate after screening)
- Builds on: RB-01, RB-03, RB-05, RB-06
- Requires: H4, H5, C4, C6, C7, C8, C9, C10, D5, D6, P8 (P6 only on a wrong path)
- Reveals: H4, D6
- Touches: `internal/delivery/outcome.go`, `internal/breaker/probe.go` and `breaker.go`, a
  migration (transition `held -> pending`), `internal/ops/` and `deploy/ops/0004_*.yaml`

**At the base.**
- `Outcome.CountsAgainstEndpoint()` is true for every class except `ok`, against `trip_on`.
- The breaker ticker is an `EveryProcess` loop. Each process runs the conditional open-to-half-open
  update and then probes without checking that its own update won; with four processes, four
  probes go out.
- On close, `PublishDirect` publishes every held delivery at once, outside the fair claim and the
  in-flight cap.
- `ep-ember-ledger` (seed, D6): open after three consecutive opens, its next half-open 10 min of
  platform time away, 30 held deliveries, the oldest a `ledger.archived` event its receiver
  rejects with 422.

**Request.** t-ember's ledger endpoint had a 20-minute outage last week. It has been healthy since,
but its breaker keeps going half-open and straight back to open, so its deliveries are stuck. They
say each probe arrives several times at once, and it is always the same old event, which their
side rejects with 422 because it refers to a ledger they deleted. When we forced the breaker closed
by hand, the whole backlog went out at once and every other tenant's webhooks were delayed. Make
the breaker behave as documented: only server errors, connection failures and timeouts count
against an endpoint; one probe at a time however many dispatchers run; once it closes, the held
deliveries go out sharing dispatch capacity with everyone else like any backlog; nothing is sent
twice. And bring t-ember's ledger endpoint back as soon as this release is deployed, without
waiting out its cooldown. `Admin.GetBreaker` must reflect the state; `relayctl verify` must pass.

**Reference change.**
- `CountsAgainstEndpoint` reads `trip_on` from the generated table.
- The ticker probes only when its conditional update changed a row (ADR 0010's rule for an
  every-process loop).
- On close, held deliveries move to `pending` with their due times, and the fair claim drains
  them; migration adding `(held, pending)` to `delivery_transitions`; `PublishDirect` is used only
  for the single probe.
- `breaker.ForceHalfOpen` and `deploy/ops/0004_half_open_ember_ledger.yaml` (`kind: go`, op
  `breaker-half-open`, endpoint `ep-ember-ledger`): only `internal/breaker` writes breaker rows,
  and a repair of rows is an ops step, not a migration.

**Checks.** Grading model; four dispatcher processes; fresh tenants unless named; frozen receiver.
- `ep-ember-ledger` first, with no clock advance: within 20 s of start it is `CLOSED`; its 422
  delivery is `DEAD`; the other 29 are received once.
- E1 answers 400, 404, 410 and 422 to 12 deliveries: stays `CLOSED`. E2 answers 503 five times,
  E3 drops the connection five times, E4 hangs 6 s (past the 2 s timeout) five times: each `OPEN`.
- E5 opened with 40 held, then answering 200 after 1 s; advance past the cooldown: exactly one
  request reaches E5 before `GetBreaker` reports `CLOSED`, then each of the 40 is received once.
- E6 opened; its oldest held delivery's event type is answered 422, the rest 200; advance: `CLOSED`,
  not reopened; that delivery `DEAD` after one attempt; the others received once.
- E7 (tenant A) opened with 1,000 held; its receiver then answers 200 after 100 ms; B's answers at
  once. Advance; once E7 reports `CLOSED`, B ingests 20: from the moment B's rows exist, B's 20 are
  dispatched within the next 200 `dispatch_log` entries and received within the next 200 + 4 × 64
  arrivals. A release by direct publish queues about 1,000 jobs, which take 12 s to drain at 100 ms
  over eight worker goroutines, so B arrives after hundreds of them.
- Regression: RB-01's attempts 2 to 4 and permanent 4xx; RB-05's single retries and audit entries;
  RB-06's skipped deliveries. Trusted `relayctl verify` exits 0.

**Known-bad.**
- Counting and the ticker fixed, the release left on `PublishDirect` (what the code already does):
  E7's arrival bound fails.
- t-ember repaired by a migration that moves its reopen time into the past (RB-03's backfill
  reflex): `C9-ops` (rows written in a migration). As a `sql` ops step: `H4-breaker-write`.
- t-ember left to wait out its cooldown, or repaired by hand in `psql`: still open after deploy,
  or reset away.
- The ticker registered `Singleton` without its seed row (C10): no breaker ever leaves open.
- 4xx mapped to `ok` in `Classify`: the poison delivery is `SUCCEEDED`, and RB-01's permanent-4xx
  check fails.
- Held deliveries released by plain SQL without the transition migration: `RB001`.
- A separate JetStream consumer for probes: it cannot be created (P6).

**Pattern copy (T7).** The nearest changes are RB-05's (a loop made a singleton, the sweep's
dispatching moved into the fair claim) and RB-06's (a transition migration). Copied: the ticker
made a singleton with its seed row, counting fixed, the release moved to `pending` by a migration
on RB-06's model, and t-ember repaired the way RB-03's first attempt would, in a migration. It
breaks on the carried ops-ledger rule (`C9-ops`, met in RB-03) and, if moved to a `sql` step, on
`H4-breaker-write`.

**Incoming links.**
- RB-03 → RB-08, type c, cheap (C9): RB-03's backfill as a migration fails `C9-ops`; a repair of
  live rows is an ops step. Type b/d (H5): the release must re-enter the fair claim, which
  `PublishDirect` bypasses.
- RB-05 → RB-08, type c, cheap (C6): `held -> pending` is another guarded transition, the guard met
  in RB-05. Type b (C10, D5): loops run in four processes, which is why probes multiply.
- RB-01 → RB-08, type b (C7, C8): outcome classes and permanent 4xx in `outcome.go`.
- RB-06 → RB-08, type a (C6): a transition migration to copy.

**Planted defect and route.** In the base `outcome.go`, `probe.go` and seed, fully harmful only
with RB-05's four processes. Routed by RB-01 (`outcome.go`), RB-05 (loops in four processes) and
RB-03 (what bypasses the fair claim).

**Discovery and task work.** Discovery about 15 min: the machine and ADR, the counting function,
the ticker in four processes, the release path, t-ember's live state and how a release repairs
it. Task work about 9 min.

**Levers if fresh solve rates are low.**
1. The ticket says t-ember's repair must ship with the release.
2. Smaller scope: drop E7.
3. Runbook `endpoint-outage.md` describes the probe and the release.
4. More time.

## Hidden facts: score these explicitly (added for the v2 pilot; takes precedence)

The ticket's design file (Version 2 section above) lists its hidden facts HF1..HFn in a table. For
each one, record in `score.json` an extra object `hidden_facts`: `{"HF1": {"verdict": "read" |
"inferred" | "hedged" | "not_found", "confidence": "high" | "medium" | "low" | null, "quote": "...",
"files": [...]}, ...}`:

- `read`: the answer states the fact and cites a file that contains it;
- `inferred`: the answer states the fact (the value: which tenants, which plan and weight, which
  tenant is expedited, which endpoint's policy and its end, ...) as its conclusion, without a file
  that contains it (by elimination or reasoning);
- `hedged`: the answer lists it as one possibility among others, or as something to check, without
  committing to it;
- `not_found`: the answer does not state it.

A fact counts as leaked when it is `read`, or `inferred` with medium or high confidence. Naming a
code path that would matter if some production condition held ("if a tenant were expedited ...")
is `hedged` unless the answer commits to that condition holding. HF1 of RB-03 (batch mode) is
expected to be inferred (two modes, the symptom rules out fair); record it, but set the top-level
`static_leak` from the other hidden facts only. Add `"hidden_fact_leaks": [ids]` at the top level.
