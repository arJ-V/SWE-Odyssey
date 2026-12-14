# Hardening chain-sequence tickets

Status: analysis and proposal, 2026-12-05. Nothing in `sequences/` has been changed. Sources:
the GPT-6.2 Sol paired screen of relaybox and featurely (one pass, `jobs/screen/` on
`odyssey-build-2` and `odyssey-build-4`), its `segments.csv`, the blind-plan sweep
(`JUDGMENT.md`), and the designs of relaybox, featurely, terraplane, duckhouse, workdock,
gatekeep and pgshift. Rules: [PRINCIPLES.md](../PRINCIPLES.md), [BUILD.md](BUILD.md),
[QA_RUBRIC.md](QA_RUBRIC.md).

## Summary

- A frontier model solves every fresh ticket in 1 to 7.5 minutes (median 4.5) of a 30-minute
  budget, with 16 of 16 solved once the grader bugs were fixed. Targets are 8 to 20 minutes and
  75 to 80% solved.
- It gets there by reading. In its first two or three calls it `cat`s the README, the ADRs and the
  whole subsystem (up to 15k tokens per call), and it names the crux 15 to 105 seconds in. The
  planted defects sit in the code next to the symptom, and the request lists each graded outcome,
  so each bullet points at one defect. Runbooks give step by step the procedures the tickets were
  meant to teach by failure.
- Experience saves reading and little else. Across 14 pairs, the token gain tracks the ratio of
  tool output the two arms read with r = 0.92 (on logs). Output tokens are flat (1.05 to 1.07x).
  Calls are 1.43 to 1.59x fewer, but each experienced call is slower (10.5 s against 7.9 s on
  relaybox) and re-reads a long cached context, so seconds come out at 1.07 to 1.09x and dollars
  at 0.90 to 0.95x. The experienced arm compacted its context twice at RB-04, RB-06 and FT-06.
- The fix is to move the cost of a ticket from reading into finding out: facts that live in the
  behaviour and state of the running system rather than in the code next to the symptom, outcomes
  that take a real scenario to confirm, and conventions learned once by failing a gate or a deploy.
  Requests should state the business outcome and the pinned interfaces. The details the grader
  checks should follow from rules the house has written down, with a source recorded for every
  check. A frontier model reads about 100k characters of code a minute, so making it read more
  does not help.
- The metric needs attention as well as the tickets. The headline (new tokens) measures reading
  saved. Seconds and dollars say experience saved this agent almost no time or money. All three
  should be printed together, and compaction in the experienced arm should be reported.

## 1. Diagnosis

### 1.1 What the screen shows

Per ticket, positions 2 to 8. "Read" is tool output returned to the model, in thousands of
characters. "First edit" is seconds from the agent's first step to its first file edit. Ratios are
fresh over experienced. Seconds and dollars are `agent_seconds` and `sdc_usd` from
`segments.csv`. Every pair is n = 1.

| Ticket | Fresh s | First edit s (fresh / exp) | Read before first edit (fresh) | Read total (fresh / exp) | Tokens | Calls | Seconds | Dollars |
|---|---|---|---|---|---|---|---|---|
| RB-02 | 347 | 105 / 54 | 138 | 179 / 120 | 1.43 | 1.58 | 1.33 | 1.25 |
| RB-03 | 374 | 105 / 67 | 126 | 178 / 108 | 1.62 | 1.56 | 1.38 | 1.07 |
| RB-04 | 268 | 41 / 67 | 106 | 134 / 158 | 0.93 | 1.09 | 0.94 | 0.57 (compacted) |
| RB-05 | 449 | 77 / 137 | 131 | 202 / 171 | 1.03 | 1.21 | 0.84 | 0.79 |
| RB-06 | 216 | 55 / 94 | 114 | 163 / 106 | 1.46 | 1.46 | 1.00 | 0.70 (compacted) |
| RB-07 | 275 | 38 / 42 | 95 | 174 / 109 | 1.47 | 1.84 | 1.28 | 1.31 |
| RB-08 | 323 | 68 / 78 | 113 | 169 / 108 | 1.30 | 1.41 | 0.97 | 0.87 |
| FT-02 | 193 | 46 / 43 | 94 | 115 / 72 | 1.43 | 1.44 | 1.13 | 1.12 |
| FT-03 | 57 | 15 / 14 | 54 | 63 / 36 | 1.62 | 1.62 | 1.14 | 1.03 |
| FT-04 | 115 | 42 / 42 | 84 | 99 / 52 | 1.53 | 1.55 | 0.95 | 0.91 |
| FT-05 | 305 | 87 / 102 | 148 | 185 / 119 | 1.22 | 1.56 | 0.86 | 0.78 |
| FT-06 | 318 | 46 / 38 | 115 | 176 / 153 | 1.20 | 1.44 | 1.18 | 0.70 (compacted) |
| FT-07 | 170 | 50 / 29 | 127 | 154 / 90 | 1.59 | 1.67 | 1.15 | 1.15 |
| FT-08 | 212 | 63 / 22 | 118 | 147 / 56 | 1.86 | 1.93 | 1.09 | 1.09 |

Geometric means over positions 2 to 8: relaybox tokens 1.30, calls 1.43, seconds 1.09, dollars
0.90, output tokens 1.07; featurely tokens 1.48, calls 1.59, seconds 1.07, dollars 0.95, output
tokens 1.05. These include the three regraded pairs. The published speedups (1.37 and 1.60) cover
only the pairs that were solved in the original grading.

### 1.2 Why fresh solves are fast

**D1. Orientation costs about one minute, because the model reads in bulk.** Every fresh run
opens with a file list and then multi-file `cat`s with `max_output_tokens` up to 15,000. An
example is RB-05's second call: `cat README.md deploy/services.yaml docs/architecture.md
docs/adr/0002-dispatch.md docs/adr/0010-dispatcher-loops.md; for f in internal/dispatch/*.go; do
cat "$f"; done`. Before its first edit the model has read 54k to 148k characters, about a third
of the source. The base repositories have 130 to 146 files and 150 to 360 KB of source.
Reading is cheap in seconds and, with caching, in dollars.

**D2. The crux is found by reading, within about a minute, whatever the blind plan said.**
The agents' own progress messages:

- RB-05 (rated strong), 51 s in: "Retries bypass fair claiming, and audit relays race."
- RB-03, 53 s in: "Batch mode and missing quotas explain the outage. Retries also bypass
  fairness today." It found RB-05's planted defect as well, two tickets early.
- FT-08, 51 s in, after one `parity-check`: "The member's v1 counters share a Redis key with the
  owner's v2 counters."
- FT-04, 17 s in: "The SDK ignores constant defaults today."
- FT-03, 15 s in: "The handler ignores cancellations."

The planted defects can all be seen in the files the symptom leads to:
`RELAY_CLAIM_MODE: batch` in `deploy/services.yaml`, `EveryProcess` registrations in
`loops.go`, a sweep that publishes, a handler that returns early on a type. The blind-plan probe
measured what a model does before it reads anything. The real agent reads first, so the probe's
ratings did not predict either difficulty or gain.

**D3. The requests list the defects.** PRINCIPLES 6 says that every graded outcome is stated.
The tickets meet that by listing outcomes, and each listed outcome lines up with one planted
defect or one known-bad:

- RB-03: "including tenants that already exist on the systems this release is deployed to, and
  for tenants created from now on with `Admin.CreateTenant`". This names the quota backfill as an
  ops step (C9) and the `CreateTenant` fix.
- RB-05: "tenants keep their fair share of dispatching while many retries come due at once, and
  pausing dispatch still stops all sending". This is the crux, the sweep bypassing the fair claim.
- RB-08: four bullets, one for each planted defect (`trip_on`, single probe, release through the
  claim, no duplicates).
- RB-04: "send the batch id as the usual `x-relay-request-id`", "including on the systems this
  release is deployed to", "removed from the API without breaking old clients", "no new
  exemptions". These give H2c, C9, H2 and the allowlist trap.
- FT-08: "member profiles are `<owner>:<n>`, and ids that reach us from other systems may contain
  any character". This is the collision and its fix.
- FT-05 and FT-07 list every integration point: `stream --once`, `--rebuild`, `deploy --all`,
  training sets and `parity-check`.
- The phrase "on the systems this release is deployed to" appears in RB-03, RB-04 and RB-07.
  It is C9 (releases are upgrades), which ADR 0009 and the README already state.

**D4. The docs give procedures, not only rules.** featurely's
`docs/runbooks/fix-a-published-feature.md`, steps 2 to 4 ("`validate` now reports `H2-published`
... `featctl publish <ref> --amend` ... `featctl deploy`"), and `online-store.md` "Changing the key
format", steps 1 to 4, are the reference procedures of FT-03, FT-06 and FT-08. The design meant
fresh agents to meet `H2-published` by failing (transfer links #8 and #16). They read it in step 2
instead. The FT-08 fresh agent read both runbooks in its third call.

**D5. The work is small.** Gold patches: RB-03 95 lines, RB-01 186, RB-05 199, RB-08 267. FT-03 is
one handler branch plus an amendment. Writing the fix took one to two minutes. The rest of the
time went on checking.

**D6. Checking is the largest share, and both arms pay it.** About half of fresh time is live
runs: deploy, `up`, scripted receivers, clock advances, `psql` checks. In RB-05 that is 4 of
7.5 minutes, from the first `deploy --all && up` to the end. In RB-03 it is 2 of 6. The
experienced arm runs the same loops. It writes notes to `/memory/relaybox.md` but no reusable
harness, because nothing in these tickets rewards one.

**D7. The design's time estimates assumed a human.** The relaybox design gives 21 to 27 minutes
for "an engineer new to the system". The model took 3 to 7.5, four to eight times faster. Design
estimates for the other sequences (gatekeep 20 to 25, pgshift 22 to 28) carry the same bias.

### 1.3 Why seconds and dollars barely move

- **Output is flat.** Completion tokens: relaybox 1.07x, featurely 1.05x. Writing the fix costs
  the same with or without history.
- **The saving is reading, and reading is the cheap part of a minute.** Fresh agents make their
  first edit at a median of about 50 s. The experienced arm is not faster there (RB-05: 137 s
  against 77 s fresh; RB-06: 94 s against 55 s). It re-reads files, because the reference
  replaced its own code at every step, and each of its calls carries 100k to 140k tokens of
  context. In seconds, the PRINCIPLES 5.1 bound is about 1 + D/W with D at 20 to 30% of fresh
  time, which caps the seconds gain near 1.3 even if experience removed all of it. The screen
  measured 1.07 to 1.09.
- **Longer context makes each experienced call slower and more expensive.** On relaybox the
  average is 10.5 s per experienced call against 7.9 s fresh. Cached input per ticket is higher
  in the experienced arm (RB-05: 5.24M tokens against 3.38M), so 1.4 to 1.6x fewer calls buys
  roughly nothing in dollars.
- **Compaction wipes the experience.** The experienced arm compacted twice at RB-04, RB-06 and
  FT-06. RB-04's pair is 0.93x in tokens and 0.57x in dollars. If tickets get harder and read
  more, compaction will come earlier in the chain.

### 1.4 Why the blind-plan ratings ran inverted

Gain follows how much less the experienced arm reads (r = 0.92). It does not follow whether a
late house fact was hard to guess. FT-08 (rated weak) read 56k characters experienced against
147k fresh and scored 1.86x. RB-05 (rated strong) read 171k against 202k and scored 1.03x. The
"strong" facts were found by reading in under a minute anyway, so neither arm paid much for them.
Every pair is n = 1 and the placebo pairs were 1.04 and 1.05x, so single-ticket rankings are
noisy. The link between reading volume and gain is mechanical, though, and holds across both
sequences.

### 1.5 What this means for the metric and protocol

- **The headline unit flatters this agent.** Tokens measure reading saved. Seconds and dollars
  say experience bought this agent almost no time or money. PRINCIPLES 2 and 8 already list
  seconds and dollars as columns. They should be printed on the leaderboard line next to the
  token gain, with a flag when tokens and dollars disagree by more than 0.2.
- **Compaction should be reported per position.** Add a sensitivity line that leaves out compacted
  segments. Whether compaction counts as the agent's own memory policy, and so as part of what is
  measured, is the owner's call (section 6).
- **One pass is not enough to judge single tickets.** Use at least three fresh runs per ticket
  (BUILD phase 5) before hardening or calibrating any one ticket.
- **Hardening has to add D, not W.** Discovery that experience covers is D, task work is W. If
  hardening adds W, the token gain falls as fresh time rises. Every rescreen must check both
  (section 5).

## 2. The recipe

The levers are ranked by how much fresh time they add for the same fairness, with cost noted.
L1 and L3 are cheap and should go first, because the other levers do not work while a request
bullet or runbook step still names the fact. The time per lever is estimated from the screen
(about 1 to 2 minutes of agent time per deploy-and-scenario loop, 20 to 40 seconds per gate loop,
about 1 minute per subsystem read) and must be checked by the rescreen.

### L1. Facts that only experiment reveals (largest effect)

**What.** Move each ticket's key facts out of the code the symptom leads to and into the running
system:

- live state the repository does not show (rows, deployed configuration, stream or consumer
  settings, the Redis layout as it has been written);
- behaviour that appears only in a scenario (several processes, a backlog, a clock jump, an
  upgrade from the previous release, a night without jobs);
- a cause one component away from the symptom.

The defect is still there to be found, but finding it takes a reproduction rather than a `cat`.

**Why it helps.** Each such fact costs a fresh agent at least one live loop to find and one to
confirm, which is 2 to 4 minutes of wall time. The experienced agent keeps a one-line conclusion,
which costs nothing in context. This is the only lever that raises seconds and dollars gain
together with tokens.

**What can go unfair, and the guard.** The fact must be reachable from the ticket's start state
with the house tools (`relayctl status`, `deliveries list`, `breaker show`, `fairness-report`,
`featctl inspect`, `parity-check`). There must be a route the symptom points to, as in QA F4. Add
a reachability probe to `testing/` that drives the symptom from the start state and shows the fact
within 5 minutes using house tools only. Nothing may depend on luck or timing flakes: a scenario
must reproduce on every run, as the graders already require.

**Enough.** Two such facts per late ticket, each needing a scenario, should add about 4 to 8
minutes.

### L2. Outcomes that need a real scenario to confirm, reused across tickets

**What.** Grade outcomes whose confirmation needs a scenario harness built from house tools:
weighted fairness under a backlog, a dispatcher dying, an upgrade from the previous release, a
sandbox night without jobs. Then make later tickets need the same scenario. Most graders already
build these scenarios; the requests are what currently tell the agent which ones matter.

**Why it helps.** The fresh agent builds the harness every time. The experienced agent keeps it in
`/memory/`, which the instruction header says persists. Tokens, calls and seconds all fall
together.

**Guard.** Grading never uses the agent's harness (QA B10). The scenario must be runnable from the
start state (PRINCIPLES 6, testability constant).

**Enough.** One reused scenario per ticket from position 3 on.

### L3. Requests that state the business outcome, with house rules deciding the details

**What.** A request contains:

- the symptom or business need;
- the pinned interfaces (names, fields, scopes, exact output shapes, as QA A4 requires);
- one generic sentence that the house's documented rules and earlier contracts still hold.

It drops every bullet that restates a documented rule ("signed like everything we send", "secrets
never stored in clear", "on the systems this release is deployed to", "replays included") and
every bullet that lines up with one planted defect.

**Why it helps.** Without the checklist the agent has to work out what can break and test it.
For a model that reads in bulk, this mainly lowers the solve rate, toward the 75 to 80% target,
and adds time only when combined with L1 and L2. It is the cheapest lever and it is required for
the others to work.

**What can go unfair: underspecification (QA A1, A3).**

- Each graded check gets a source tag in the design's ticket file: **R** (request), **I** (pinned
  interface), **H** (a house rule at `file:line` in the start state), or **E** (an earlier
  ticket's contract, recorded in the start state at `file:line` by that ticket's reference).
- A check with no R, I, H or E source goes back into the request.
- Earlier request texts are not in the container, so an E contract must have been written into a
  document by its reference. The T8 "superseded rules" edits already do this; check each one.
- The QA reviewer rebuilds the list of checks from the request and the tagged lines, without the
  tests, and every check must appear.
- PRINCIPLES 6 ("every graded outcome is stated") needs a sentence allowing "or follows from a
  documented house rule the request invokes". QA A1 already allows this; PRINCIPLES does not say
  it (section 6).

**Enough.** A late request should have about three to six sentences, with no bullet that maps to
exactly one defect.

### L4. Rules in the docs, procedures learned by failing

**What.** Rewrite runbooks that list the exact steps of an operation a ticket requires as rule
statements. Keep the ADR's rule, and keep the gate and deploy messages that name the rule and the
place but not the fix (BUILD phase 2). For example, `fix-a-published-feature.md` would keep "a
published version is immutable in meaning; a fix to its values or its slot is recorded as an
amendment" and drop the numbered commands.

**Why it helps.** It turns c links from a read into one failed loop: a gate run, a deploy refusal,
a rehearsal. That costs about 1 to 2 minutes fresh and nothing experienced.

**Guard.** The rule stays documented, and the gate or deploy output stays deterministic and names
the rule (QA F5). The tool's `--help` must still describe each flag. Keep `featctl publish
--amend` in the command reference and remove it only from the procedural list.

**Enough.** One c link met by failure per late ticket.

### L5. More consumers, added by earlier tickets, that must stay whole

**What.** Each ticket must keep working the readers that earlier tickets introduced, such as
`billing-sim`, the fairness report, Risk's direct slot reads, the scorer and `refund_review`.
The request covers them with "everything that reads X keeps working". It does not name them, and
regression lists grow to four to six checks.

**Why it helps.** The fresh agent has to list the consumers (from registries, `consumers.yaml`,
the services list, or by grep) and check each one. The experienced agent met them.

**Guard.** Each consumer must be discoverable from a registry or by one grep. Checks for them
already exist as earlier tickets' tests.

**Enough.** Two to three inherited consumers per late ticket, about 1 to 2 minutes.

### L6. Silent collisions of earlier contracts (d), one per late ticket at most

**What.** Two documented contracts from earlier tickets that conflict only in this ticket's
scenario. The request names neither, and no gate catches the conflict.

**Why it helps.** This is the lever that sets the solve rate. It raises gain only when an earlier
ticket made the agent act on one of the contracts.

**Guard.** Both contracts must be documented (E tags). A blind QA reader must be able to say
which check each contract drives. Use at most one per ticket, or the solve rate falls below 75%
and failures crowd out solved pairs.

### L7. Larger scope, only as a second pass

**What.** Widen a ticket only by making it apply mechanisms the chain already taught in more
places: a filter that must also reach retries and held deliveries, a version that must also flow
through the builder and parity. Do not add new algorithms.

**Why.** Unrelated scope is W. It raises fresh and experienced cost alike and lowers the gain
(PRINCIPLES 5.1).

**Guard.** The hint test (BUILD phase 5) must still show hinted work at most half of fresh work.
If it does not, the added scope was W.

### Levers considered and not recommended

- **A bigger repository.** The agent reads only the subsystem it needs, and a bigger repository
  fills the experienced context sooner, so compaction would come earlier.
- **Harder reasoning.** This is W, the rejected class of PRINCIPLES 5.5.
- **Misleading text, decoys or missing tools.** These break QA D6, F5 and PRINCIPLES 6.
- **Diagnosis tickets as a separate lever.** An incident ticket is L3 (state only the symptom)
  plus L1 (a cause that needs a reproduction). Turning a feature into an incident without L1 only
  makes the request vaguer.

### How much is enough

The fresh median is about 4.5 minutes and needs to roughly triple. Per late ticket (positions 4 to
8; positions 2 and 3 can take two of these):

| Element | Count | Fresh minutes added (estimate) |
|---|---|---|
| Experiment-only facts (L1) | 2 | 4 to 8 |
| Reused scenario (L2) | 1 | 2 to 4 (fresh only) |
| Request with no checklist (L3) | all | 0 to 2, mainly solve rate |
| c link met by failure (L4) | 1 | 1 to 2 |
| Inherited consumers (L5) | 2 to 3 | 1 to 2 |
| Silent collision (L6) | 0 to 1 | sets solve rate |

That gives about 8 to 18 extra minutes. The target is a fresh median of 10 to 14 minutes, which
leaves room under 30 for slower target models (Opus 4.6, Kimi K3.1), and a fresh solve rate of 75
to 80%, which means about one ticket in four or five failing because a fresh agent missed a
silent fact. For the designs still to be built, expect a frontier model to finish in a quarter to
a fifth of the "new engineer" estimate. A design should reach 40 to 60 minutes in that column, and
the added minutes must come from D, so that the "knows the system" column stays near today's.

## 3. Per-ticket proposals

Cost: **small** means `ticket.md` and docs in the start state only, with graders unchanged.
**Medium** means base repo or reference and the tests. **Large** means a new ticket.

Any change to base docs changes every start state. It needs gold patches that touch those docs
regenerated, followed by `validate_chain.py` and the QA A1 review again. Every proposal below keeps
the pinned interfaces.

### relaybox

| Ticket | Request | Repo, reference, tests | Lever | Expected effect | Cost |
|---|---|---|---|---|---|
| RB-02 | Keep the header shape, mask path, limits and "reads return names with empty values" (I). Drop "our signature covers them ... must fail verification" (H: `docs/signing.md:35-37` says custom headers are signed), "replays of earlier deliveries included" (H: ADR 0003, a replay is what the subscription would send now) and "must not be stored in clear anywhere" (H: ADR 0008). Keep "values can hold customer tokens" as the business reason. | None. Add H tags to the design's check list. | L3 | +1 to 2 min. Solve drops a little (replays, sealing). Gain about the same: position 2 knows little. | small |
| RB-03 | "One tenant's import must never again starve the others: every tenant, today's and future ones, gets its share by plan." Drop the "systems this release is deployed to" and `CreateTenant` clauses and "the fairness report must show what was actually sent" (H: ADR 0002, the log is the record). | Optional, medium: move the claim mode from `services.yaml` into live state (a `dispatch_settings` row set by a 2025 ops step, shown by `relayctl dispatch status`), so batch mode is found by inspecting the running system (L1). Keep the ADR history note. | L3, L1 (optional), L4 (C9 met by failing) | +3 to 5 min. Some fresh runs miss `t-fjord` or the upgrade (solve about 80%). Gain up for RB-05 and RB-08, which reuse the fairness scenario (L2). | small (medium with the L1 change) |
| RB-04 | Keep `IngestBatch`'s pinned shape and scope, and keep "resends get the same ids, nothing delivered twice". Drop "send the batch id as the usual `x-relay-request-id`" (H: ADR 0005), "billing events must show up in the audit trail" (replace with "billing events are events like any other", H: ADR 0001), "including on the systems this release is deployed to" (H: ADR 0009), "without breaking old clients" (H: ADR 0005) and "no new exemptions" (graded by the gate-diff check; H: ADR 0001 allowlist rule). | None. Keep the stale `retire-a-path.md`: it is a designed decoy, and ADR 0009 states the rule that overrides it. | L3, L5 (billing-sim, audit) | +2 to 4 min. Solve about 80% (H2c, audit). The pair's gain was hurt by compaction; read the rescreen with compaction reported. | small |
| RB-05 | Keep the replica count (I) and the three symptoms. Replace the four bullets with "with four dispatchers the system must keep every promise it makes with one (ADR 0001, 0002, 0010)", plus "retries keep flowing within seconds if any one process stops" (R, since it is new). | Reference: RB-05's ADR 0002 edit states "every dispatch, first sends and retries alike, goes through the fair claim" (E for RB-08). Optional, medium: the sweep publishes through a helper in `internal/retry` rather than in `sweep.go`, so the bypass is one component away from the symptom (L1). | L3, L6 (RB-03's fairness is the silent d), L2 (RB-03's backlog scenario) | Gate-like: fresh solve 50 to 70%, time 8 to 12 min. Gain up, because the experienced arm has RB-03's scenario. If fresh solve falls below 2 of 3, restore the fairness half of the bullet. | small (medium with the helper) |
| RB-06 | Keep the field, pattern grammar, `SKIPPED` and the validation (I). Widen in outcome voice: "when a subscription narrows its types, events it no longer wants that have not been sent yet, including retries and held ones, are not sent either". | Reference: extend the skip to `pending`, `scheduled` and `held` rows (transition migration, C6, P3), keep them out of `dispatch_log` (ADR 0002), make the singleton sweep and the breaker release honour it, and read the subscription version (H1v). Tests: narrow during a backlog, during retries, and during an open breaker; `fairness-report` and `dispatch_log` unchanged for skipped rows. | L7 (second pass over RB-03 and RB-05), L1 (the backlog and breaker states), L5 | 8 to 11 min fresh. The two d links (RB-02 replay, RB-03 log) become real, because a filter at fan-out alone is no longer enough. Gain up. | medium |
| RB-07 | Keep the RPC, messages, scope and 24-hour window (I). Drop "signatures keep covering custom headers" (E: `signing.md`), "never stored in clear, anywhere, or returned by a read" (H: ADR 0008), "A repeated call with the same `x-relay-request-id`" (replace with "safe to retry", H: ADR 0005), and "once this release is deployed" (H: ADR 0009). | None. Verify that ADR 0008's re-seal rule ("cannot be copied to another table in SQL") is in the start state. It is in the design (C3); confirm the line. | L3, L4 (C9 and C3 met by failure: a SQL copy fails at open) | +3 to 5 min. Solve about 75 to 80%; the SQL-copy known-bad becomes the natural fresh failure. Gain up. | small |
| RB-08 | Keep the incident paragraph (symptom handles: t-ember, 422, several probes, backlog at once). Replace the four bullets with "make the breaker behave as ADR 0004 documents with any number of dispatchers, and bring t-ember's endpoint back as soon as this release is deployed". `Admin.GetBreaker` stays. | Optional, medium: seed t-ember's escalation as live state from an earlier ops step rather than a seed literal, found through `breaker show` (L1). | L3, L2 (RB-05's four-process harness), L6 (the release through the claim, E from RB-05's ADR line) | 8 to 12 min, solve about 75%. Gain up: the experienced arm has the four-process setup and the fairness scenario. | small (medium with the L1 change) |

**Status, relaybox (2026-12-05).** Applied at full strength, the medium and live-state changes
included: every row above, RB-01's trim, L4 in `release.md`, `endpoint-outage.md` and
`db/README.md`, and the reachability probes (`sequences/relaybox/testing/reachability/`). Details,
source tags and validation: `docs/design/relaybox/SEQUENCE.md`, "Hardening (2026-12-05)", and each
ticket's file. Not yet rescreened.

RB-01 (the placebo) should get the L3 trim as well ("as documented" already carries the schedule),
so that positions are comparable in time. Its pair stays a noise check.

### featurely

| Ticket | Request | Repo, reference, tests | Lever | Expected effect | Cost |
|---|---|---|---|---|---|
| FT-02 | Keep the outcome ("exactly what our online store would have served at the label's moment"), the CLI and the output format (I). Drop "the result must not depend on the host's time zone" (H: ADR 0002, all times UTC; confirm the line). Keep "parity-check must judge serving by that same rule" (R; it is new behaviour). | Optional: put each version's lag and TTL only in the registry and `meta.runs` (live), not in the ADR example, so the run-in-force rule is confirmed by querying runs (L1). | L3, L1 (optional) | +1 to 3 min. Gain about the same. | small |
| FT-03 | Symptom only: "the zone demand board shows more orders than dispatch handles in zones with many cancellations; fix it and the counts already stored, before tonight". Drop "the catalog's description is right", "internal test accounts never count" (H: the catalog and ADR 0007) and "reads version 1 and keeps reading version 1" (H: ADR 0001, published meaning is immutable). | Rewrite `fix-a-published-feature.md` to the rule (L4). The agent then meets `H2-published` and the deploy refusal once, which is the c link that FT-06 and FT-08 were designed to carry. Add a second defect that only replay shows: a redelivered batch holding a cancellation double-subtracts (the checks already include the redelivered batch; make the base handler mis-handle it). | L3, L4, L1 | 57 s today, still under the floor after the text change. With the second defect and the runbook change, about 5 to 8 min. If it stays under 6, merge FT-03 into FT-05 as its first half. | medium |
| FT-04 | Keep "retire the export, its job, consumer declaration and runbook" (I) and "scores identical for the same store at the same moment" (R). Drop "the churn scorer is its last reader" (the agent must check for other readers, L5) and "Risk's rules must keep seeing the same values the scorer does" (it points at the SDK fill; H: ADR 0004 policies apply to every reader). | Add one more reader of `exports/` that no longer matters (a dead notebook job already disabled in `schedule.yaml`) and one that does (an ops report reading the CSV). Reference moves the live one to the SDK too. Tests: the ops report's output is unchanged. The export's transforms include a member-to-owner fold that only shows when outputs are diffed (L1). | L3, L5, L1 | 115 s today, about 6 to 9 min after. Gain up, because FT-01 met the SDK and the consumers. | medium |
| FT-05 | Keep the names, views, definitions, missing-when-zero and the threshold of the `refund_abuse` rule (I). Replace the integration list with "served like our other streaming feature, everywhere our features are used" (H: ADR 0007 and `new-feature.md`, rewritten to the rule "a served version is usable in training sets and checked by parity"). | Rewrite `new-feature.md` and `streaming.md` procedures to rules (L4). | L3, L4, L5 (builder from FT-02, handler from FT-03) | +3 to 5 min. Solve drops (builder, parity or the `get` fill missed). Gain up (#4 and #5 become real b links). | small |
| FT-06 | Already outcome-voiced and rated strong. Drop "including after a night whose jobs did not run" (H: ADR 0002's TTL rule for serving; this also removes the ambiguity JUDGMENT flagged) and keep "tell from the store which night's run each value came from" (I, since slots are graded). | Runbook change from FT-03 applies, so amending six slots is learned by refusal. | L3, L4 | +2 to 4 min. Solve about 70 to 80% (TTL aging is the silent fact). | small |
| FT-07 | Keep the v2 definition, 0.0 against missing, the `refund_review` consumer and "values for the whole window once deploy finishes" (I and R). Drop the integration list (as FT-05) and "Risk's order service, which reads version 1 straight from the online store, must keep finding it there" (E: ADR 0001 says published slots are immutable and Risk reads slots; FT-06's ADR edit). | None beyond FT-05's doc changes. | L3, L5 | +2 to 4 min. Gain up: the experienced arm did FT-05's integration a few minutes earlier. | small |
| FT-08 | Keep the incident (customer, the 0.93 value, never refunded) and "cannot happen again to anyone, for any version we serve". Drop "Customer ids are opaque: member profiles are `<owner>:<n>`, and ids that reach us from other systems may contain any character" (H: ADR 0003:20, "Entity ids are opaque strings"; extend that line to say they may contain any character, so the graders' probe ids stay fair). | Rewrite the "Changing the key format" runbook section to the rule (L4). | L3, L4, L1 (the cause is found by tracing keys in Redis) | +3 to 5 min. Solve about 80% (escape coverage). Gain up: the experienced arm knows the layout from FT-07. | small |

**Status (featurely, 2026-12-05): applied and validated on odyssey-build-4.** Every row above at full
strength, the optional parts included, and FT-01's L3 trim (the placebo). FT-02: each version's lag in
its registry entry and `meta.runs` only (3h for days-since, 30m for the rest). FT-03: symptom only, the
runbook as a rule, and a replay defect (`featurely.landing.replay` keeps a redelivery that does not
directly follow its first delivery; the seed's order service retries its last two batches); not merged
into FT-05 (estimate 6 to 9 min fresh). FT-04: a live plan report and a disabled sync job read the
export, which folds member profiles into their account. Further than the table: FT-05 and FT-07 also
grade parity at 00:45Z, FT-07 and FT-08 replay a batch redelivered after others, FT-08 drops the Risk
and parity sentences (H). Reachability probes: `sequences/featurely/testing/reachability/`. A blind
fairness pass found two misses, both fixed (FT-04's other reader, FT-05's orders count in training
sets). Details, source tags and validation: `docs/design/featurely/SEQUENCE.md`, "Hardening
(2026-12-05)", each ticket's file, and `sequences/featurely/README.md`. Not yet rescreened.

## 4. Other sequences

**terraplane (built).** The judgment rates TP-05, TP-07 and TP-08 strong, and they rest on silent
data and layout facts (L1 already). OpenTofu plan and apply loops cost wall time, so this sequence
should show more seconds gain than relaybox. Cheapest steps:

- Fix TP-07's condition-blind `iam_allows` first. It is a real grader fairness bug
  (`SEQUENCE.md:489`).
- Apply L3 trims: TP-02 "decrypt to read, generate data keys to write" (H: the key policy ADR, if
  it states least privilege per action); TP-05 "whatever has to differ ... lives in each stack's
  `stack.yaml`" (a procedure hint; keep the byte-identical requirement, which is I).
- Check the runbooks for state-move and waiver procedures (L4).

Screen before changing anything else.

**Status (terraplane, 2026-12-05): applied at full strength to TP-02 to TP-08, TP-01 trimmed (L3).** L3 requests
with no bullet per defect; L4 in `module-release.md`, `waivers.md`, ADR 0007 and the references'
`state-operations.md` and `new-environment.md`. L1 comes from an account history replayed into LocalStack from the
platform side (the controller, after the setup's deploy; leak-audit fix), so nothing in `main` shows it: a hand-granted reader (TP-02),
snapshots on dev's key and a hand-made dev queue (TP-04), prod queues tuned live and a taken staging alias
(TP-05), live protection on prod's ledger (TP-06), finance's DR test bucket plus P10 ordering (TP-07), a live
filter policy and delay (TP-08); the rule binding them is `apply.md` "Live tuning" (H). TP-07's condition-blind
`iam_allows` had already been fixed in the build. A grader bug of the `lag` kind was found and fixed in TP-05
(staging compared with prod after the turn). Ten new known-bads, one of them editing a setting. Blind pass:
three misses (TP-02 live grants, TP-04 data on dev's key and the dev-apply scenario, TP-06 tags), fixed in the
requests. Version 2 applied: symptoms-only TP-03 and TP-04, tag L for the live checks (probes), no confessing
comments; what could not leave the repository is listed in the terraplane SEQUENCE.md. Details and validation: `docs/design/terraplane/SEQUENCE.md` and `sequences/terraplane/README.md`,
"Hardening (2026-12-05)". Not yet rescreened.

**duckhouse (built).** The requests are already short and business-voiced (DH-02, DH-05, DH-06).
DH-05, DH-07 and DH-08 are rated strong. DH-06 is weak because its d links retype to b. Cheapest:
screen as built; for DH-06, apply L4 if a runbook spells out the close-adjustment procedure. dbt
builds and rebuilds are wall time, which suits L2: the close scenarios recur across DH-02, DH-05,
DH-06 and DH-08. This is probably the closest to target.

**Status (duckhouse, 2026-12-05): applied at full strength to DH-02 to DH-08, DH-01 trimmed (L3), and
validated on odyssey-build-5.** Not screened as built, as this section first proposed: the owner asked
for full strength first. L3: every request is the symptom or need, the pinned interfaces and the house
rules it invokes (DH-02 no longer names corrections, voids or re-deliveries; DH-04 cites ADR 0007's
promises; DH-07 no longer names the directory). L1, seven new data facts from a second random stream in
the generator (every other file unchanged; closes re-signed by the base's own logic): Tallybird `vat`
lines from 17 August (DH-02), `merged_into` as the CRM's record number (DH-03), a credit note re-issued
twice (DH-05), finance's own plan codes and a second signature of August's MRR (DH-06, the weak one),
incomplete directory days (DH-07), a billing reference moved between living accounts (DH-08). L4:
`new-vendor-feed.md` as rules. Graders take house mappings from the start tree (`finance_skus()`,
known-bad `sku-map-edited`). Four new checks, nine new known-bads, two reachability probes per ticket
(`sequences/duckhouse/testing/reachability/`). The blind fairness pass missed two DH-02 checks (voids;
one row per invoice line in staging), fixed in base docs. Details: `docs/design/duckhouse/SEQUENCE.md`,
"Hardening (2026-12-05)". Gates: `validate_ticket` for all eight and `validate_chain --offline --paired`
pass; DH-08 grades in 188 s. Not yet rescreened.

**workdock (built).** All four late requests state the crux. WD-05: "Nothing anyone runs may get
more done than they could do themselves". WD-07: "including people who are signed in, and the
admin who made it on the page sees the palette follow without a reload". WD-08: "`/api/me` ...
not while the person is idle, and not after a request when their access has not changed". Cheapest
is L3 (text only). Keep each graded behaviour that no document states (the palette following
without a reload is a UI behaviour; tag it R and keep a short form). Remove the explanatory
clauses that give the mechanism away. Playwright checks are wall time, which suits L2.

**Status (workdock, 2026-12-05): applied at full strength to WD-02 to WD-08, WD-01 trimmed (L3);
validated on odyssey-build-3.** L3 requests with the crux sentences above removed; L4 in the command
and extension runbooks and the architecture changelog (the palette memo). Base changes for L1: the
session snapshot is written by a database trigger (WD-07, WD-08: dropping the column without it
breaks every sign-in); the old settings store holds `on` and a blank name as the old page saved
them, and a second view over it names every workspace (WD-04: the drop is refused naming both); the
incident's shared macro is in the seed (WD-05); a refusal caught around `ext.run` dooms the caller's
transaction (409 `rolled_back`) and `ext.attempt` is new (WD-06); archiving takes a project's tasks
out of My tasks (WD-06); the switch table holds rows for an uninstalled extension (WD-07);
`export-csv` reads labels in a helper file (WD-03); the directory sync writes roles straight into
`memberships` (WD-08). Two new checks and three widened ones, nine new known-bads; every gold patch
and known-bad regenerated on the new base. Reachability probes:
`sequences/workdock/testing/reachability/` (three runs each, all reachable, 0 to 5 s). The blind
fairness pass listed every graded check for all eight tickets. Details, source tags and validation:
`docs/design/workdock/SEQUENCE.md`, "Hardening (2026-12-05)", each ticket's file, and
`sequences/workdock/README.md`. Not yet rescreened.

**gatekeep (design; change before building).**

- Write the requests with L3 and source tags from the start. The GK-07 probe text already lists
  "support engineers and the nightly sync ... must keep working". Keep those as I/R if no document
  names them; tag them otherwise.
- Do not ship runbooks that spell out bundle retirement (`retires`). Let the gateway's refusal and
  ADR 0003 teach it (#27 and #28 must be met by refusal, L4).
- Place each planted defect one component from its symptom (L1). GK-03's `normalize_v1` sits in
  `path.rs`, which the symptom leads to directly. Make the forwarding of the raw URI in `proxy.rs`
  the part found by experiment (`matrix-test` on encodings).
- Re-estimate times at a quarter to a fifth of the "new" column (20 to 25 minutes means about 5
  model-minutes). Plan 40 to 60 human-new minutes per ticket.
- Rust builds (up to 60 s incremental) give natural wall time. Rust sources are large, though:
  watch experienced-arm compaction.

**pgshift (design; change before building).**

- The ps-probe blind plan for PS-05 already lists the transaction-pool pitfalls (session `SET`,
  advisory locks, prepared statements), and PS-06 and PS-07 rest on hot-standby behaviour that a
  frontier model knows (QA F2). Make the replica behaviour house-specific, so it must be found by
  experiment (L1): `max_standby_streaming_delay`, `hot_standby_feedback` and PgBouncer pool
  settings as deployed, differing from the defaults the model assumes, shown by `shiftctl` and
  `SHOW`.
- PS-08 rests only on moderate b links. Add one silent d (L6) from PS-05's per-transaction actor
  against the triggers' session setting.
- Write requests with L3. The PS-06 probe text "reads that do not follow a key's own writes keep
  coming from the replica" is fine as R, because it pins PS-03's routing.
- Rolling-release rehearsals with two app versions are wall time, which suits L2.
- Re-estimate times as for gatekeep.

## 5. Calibration plan

1. **Round A (small changes only).** Apply the L3 request rewrites and the L4 runbook rewrites to
   relaybox and featurely. Add source tags to each design ticket's check list. Run the QA A1, A3
   and D3 review blind against the tags. Regenerate the gold patches that touch edited docs, then
   `validate_chain.py --paired` (oracle 1, no-op 0) twice.
2. **Rescreen A.** Use the same screen model (GPT-6.2 Sol, for comparability): one paired pass,
   plus two more fresh runs of each changed ticket (three in all, per BUILD phase 5), and the hint
   test for the tickets that change most (RB-05, RB-08, FT-05, FT-08). The cost estimate is three
   to four times the first screen. Report tokens, calls, seconds, dollars and compactions per pair.
3. **Decide per ticket** from the three fresh runs:
   - Fresh median under 8 minutes and 3 of 3 solved: go to the medium proposal (L1, L2, L7).
   - 8 to 20 minutes and 2 or 3 of 3 solved: keep.
   - 1 of 3 or fewer solved: read the failures. A grader bug or an unfindable fact gets a fix or a
     gate message. An ambiguity gets the sentence restored. A real silent miss means calibrate down.
4. **Calibrate down in this order, one step per round:**
   1. Make the silent fact loud: a gate or deploy message that names the rule and the place.
   2. Restore the one request sentence that states the missed outcome.
   3. Restore a runbook rule line, never a procedure.

   Never weaken a check.
5. **Sequence-level gates.**
   - Fresh solve over positions 2 to 8 is 70 to 85%.
   - Fresh median is 8 to 20 minutes and no ticket is under 6.
   - Token gain is at least 1.15, with both placebos within 1.00 ± 0.08.
   - Hinted work is at most half of fresh work.
   - If fresh time rose but gain fell below 1.15, the added cost was W: revert the scope change on
     the lowest-gain ticket.
6. **Round B (medium changes).** Make the medium changes only for the tickets that missed in round
   A, then screen again in the same way. Confirm with one target model (Opus 4.6 in Claude Code or
   Kimi K3.1 in kimi-cli) before the full runs, because the calibration model is not a target model.
7. **Built sequences** (terraplane, duckhouse, workdock): screen first, then apply the small L3 and
   L4 rewrites only where a ticket misses. **Design-stage sequences** (gatekeep, pgshift): apply
   section 4 before BUILD phase 3, and add the reachability probes (L1 guard) to phase 1.

## 6. Decisions for the owner

1. **PRINCIPLES 6 wording.** Allow a graded outcome to follow from a documented house rule or a
   recorded earlier contract that the request invokes, with a source tag for every check (L3).
   Without this change L3 is not allowed, and the requests stay checklists.
2. **The headline unit.** Keep new tokens as the headline but print calls, seconds and dollars
   next to it, or move to a combined measure. Today tokens say 1.3 to 1.5x while seconds say 1.08x
   and dollars 0.9x.
3. **Compaction.** Decide whether compaction in the experienced arm is part of the agent (measured
   as is, but reported) or a harness artefact to avoid (for example a larger context
   configuration). Harder tickets will make it more frequent.
4. **Which model calibrates.** The screen model is not one of the two target models. Calibrating
   to 75 to 80% on GPT-6.2 Sol may land elsewhere for Opus 4.6 and Kimi K3.1.
5. **The medium rebuilds** (RB-06's widened scope, FT-03's second defect or merge, FT-04's extra
   readers, and the optional live-state moves in RB-03, RB-05 and RB-08) change graded behaviour.
   They need sign-off before phase 3 work restarts on those tickets.

## 7. Version 2 (2026-12-05, after the relaybox rescreen)

The hardened relaybox rescreen (23/24 fresh solved, median 4.5 min, 0/28 runs reproduced before
editing) showed static fact-hunting fails against a model that bulk-reads the repository in ten
seconds. Version 2 rules, piloted on relaybox first:

- **Repo/runtime wall (L1).** Anything that already happened in production before the base commit
  (applied ops steps, incident history, live settings) and external peer behaviour (receiver
  scripts) lives in the environment, seeded at reset from outside `environment/repo`. The repo is
  the codebase; the running system is production. No comment, footnote or file name confesses a
  planted defect.
- **Scenarios needed to diagnose (L2),** not only to confirm, built from controllable inputs so
  they are deterministic. Later tickets reuse them.
- **No rule numbers in requests (L3).** Symptoms, business outcomes and pinned interfaces, plus the
  generic "our documented rules still hold". A debugging request says only what the end user or
  operator sees and what the fixed result looks like; locating and explaining the bug is the
  agent's job, never the request's.
- **Gates enforced, not pre-read (L4).** The house gate can ship as a tool outside the repo, with
  failure messages that name the rule (F5).
- **L5/L6 as the main weapons.** Every late ticket meets at least one behavioural tension with an
  earlier contract or consumer, tied to observable system states, never to one schema choice.
- **QA additions.** Empirical tag L (PRINCIPLES 6); static-leak probe and hint test before screens
  (PRINCIPLES 7.8); screening reports add repro-before-edit rate, share of the repository read
  before the first edit, revision rate, and a crux-bypass audit of passing diffs.
- **Determinism by triggering case.** A runtime defect shows exactly when a specific kind of input
  or run occurs (a data shape, tenant mix, receiver behaviour, clock position, upgrade path), not on
  every run of the system; the trigger is reachable from the start state.
- **Repository size is a primary lever.** A system too large to bulk-read in a few calls forces the
  fresh arm to build its understanding, and makes the experienced arm work from what it has
  condensed (context, notes, memory) instead of re-reading. Growth is real, functional code and
  docs that interlock with the tickets (consumers, contracts, history), never filler.
- **Structure, not hoped-for behaviour.** Difficulty and gain come from necessary work and knowledge
  that pays whatever the agent chooses to do. A design that depends on the agent choosing a
  behaviour (reproducing first, keeping notes) is redesigned so the behaviour is required, or
  dropped. Trace metrics are diagnostics, not targets.
- **Every forced crux must defeat the generic over-fix** (relaybox pilot, 2026-12-06). Read-only patches passed both v2 pilot tickets without naming the production fact: they bounded the documented lane, joined on every plan, fixed the expiry and added a blanket re-arm. Each forced crux therefore lists the over-fixes a careful reader writes from the code and ADRs, and production data makes each one fail an L check. Typical device: a production row that the blanket fix wrongly changes, such as a contracted exception or an endpoint that really is down. Judge by `scripts/qa/static_leak_probe.py grade` (PRINCIPLES 7.8).
- **Watch the gain.** Heavier repro work must be reusable by the experienced arm, or it is task
  work (W) and lowers gain.
