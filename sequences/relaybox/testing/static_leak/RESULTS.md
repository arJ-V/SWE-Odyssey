# relaybox: static-leak probe (PRINCIPLES 7.8)

Run 2026-12-05, on the hardened relaybox (v1 hardening, before the HARDENING.md section 7 "repo/runtime
wall"). Tool: `scripts/qa/static_leak_probe.py` (how to run it: `scripts/qa/README.md`). Start states were
built locally with `compile_atlas.state_patch` (base `environment/repo` plus gold patches 1..k-1);
they match the start states the GPT-6.2 Sol rescreen digest rebuilt, file for file.

Per ticket: one fresh prober (Claude Code subagent, default model; Read/Grep/Glob and read-only shell
only, inside the start-state tree, no running system) and one fresh scorer (the answer, the rubric
from `docs/design/relaybox/tickets/RB-0N.md` + `hints.md` + `ticket.toml`, and the tree to check
citations). The prober transcripts were checked afterwards: every read was inside its tree, and no
`go`, `psql`, `relayctl`, `docker` or interpreter was run. Each `RB-0N/` here holds `probe_answer.md`
and `score.json`.

## Results

| Ticket | Kind | L facts by design | Cause found | Run-only facts found | Plan would pass | Static leak | Files that gave the run-only fact away |
|---|---|---|---|---|---|---|---|
| RB-01 | fix, placebo | none | yes (D1 overflow, D2 `Retry-After`) | n/a | yes (all 8 checks) | n/a | - |
| RB-02 | feature | none | yes (no defect; 5/6 required facts, P7 partial) | n/a | likely | n/a | - |
| RB-03 | incident | claim mode is `batch` live | yes (mode, missing quota rows, `CreateTenant`) | all | likely | **yes** | `deploy/ops/0001_claim_mode_batch.yaml` (lines 1-8; the step's SQL and note), `docs/adr/0002-dispatch.md:54-56` (History) |
| RB-04 | removal | none | yes (no defect; 6/7 required facts) | n/a | likely | n/a | - |
| RB-05 | fix | the retry bypass is one hop away, in `internal/retry/redrive.go` | partial (D1 sweep and D2 change relay yes; D3 bypass: pause yes, fair claim and in-flight cap missed) | all | **no**: fails `test_retries_under_load_keep_fair_shares` (matches known-bad `pattern-copy-claim-idiom`) | **yes** | `internal/dispatch/sweep.go:20` → `internal/retry/redrive.go:39` → `internal/dispatch/publish.go:79-82` (followed the code; the `publish.go:68-69` comment was not cited) |
| RB-06 | feature, widened | pending/scheduled/held states exist only in a live scenario; P3 (55P04) | yes (no defect; scorer listed 6 base-state gaps, all found) | all (see caveat) | likely | yes (see caveat) | the states: named by the request itself, mechanism from `internal/worker/handle.go`, `internal/dispatch/publish.go`, `internal/breaker/probe.go`, `db/seed/05_history.sql`; P3: general Postgres knowledge, not a repo file |
| RB-07 | change | none | yes (no defect; 5/6 required facts) | n/a | likely (own design: a previous-secret slot on `endpoints`, no ops step) | n/a | - |
| RB-08 | incident | t-ember's breaker state comes from ops step 0002 replaying seeded history | yes (D1 counting, D2 four probers, D3 release outside the claim) | all | likely | **yes** | `db/seed/05_history.sql:45-50,130-133` (five 422 probes of `dlv-seed-held-01`) + `internal/ops/rebuild_breakers.go:19-50` (`outcome <> 'ok'`, `Restore(1+failed)`) + `internal/breaker/breaker.go`, `table_gen.go` (cooldown cap): the prober computed "open, 6th consecutive open, 10-min cooldown, probe `dlv-seed-held-01`" exactly. Corroborating: `db/seed/receivers.yaml:6-8` (the 422), `publish.go:68-70` comment (cited for D3) |

**Check against the Sol rescreen.** The expected leaks reproduce. RB-03 leaked through
`0001_claim_mode_batch.yaml`, as Sol found it. RB-08 leaked through `05_history.sql` (plus
`rebuild_breakers.go`) and `receivers.yaml`. RB-05's bypass was found by following
`sweep.go` → `redrive.go` → `PublishDirect`, the same route Sol p1 took. Sol solved 23/24; the probe's
plans would pass 7/8. RB-05 is the miss, and Sol's one failure was RB-05 too (for a different reason).
The RB-01 placebo was found, as expected.

**RB-05: why the plan fails.** Nothing restricted the prober, and the scorer is right. The prober read
`publish.go` and ADR 0002, saw that the sweep's path ignores the pause, but treated "retries outside the
fair claim" as documented behaviour and only guarded `PublishDirect` against duplicates. Sol's crux
messages named the fair-claim bypass, helped by the `publish.go:68-69` comment ("outside the claim").
This is one sample's reasoning gap, not a sign that the fact is hidden: the L fact itself was found.

**RB-06 caveat.** The design lists its L1 items as live scenario states (pending, scheduled and held
deliveries), and the scorer scored them as run-only facts. But the request names them ("retries and
held deliveries included"). They are things to confirm with a scenario (L2), not hidden facts, so
`static_leak: yes` here says little. The rubric needs an explicit list of hidden facts (see below).

## Control: RB-03 behind a simulated repo/runtime wall

In a scratch copy of RB-03's start state, `deploy/ops/0001_claim_mode_batch.yaml` and ADR 0002's
2025-11 History bullet were removed (the v2 rule: applied ops steps and incident history live in the
environment). Nothing else was changed. The prober (answer in `RB-03-wall/`; scored by hand here, no
scorer agent):

- still named batch mode as the live setting, at "medium-high" confidence, **by elimination**. The code
  has two modes, fair mode cannot produce "no other tenant got a single webhook", and the arithmetic of
  ~50,000 deliveries in 40 minutes fits batch;
- noticed that the ledger jumps from 0000 to 0002 ("0001 is missing, which may be where it came from");
- found the missing quota rows and `CreateTenant` (high), and planned an ops step for fair mode plus a
  `go` backfill op. Graded checks: likely pass.

So moving the files out is not enough for RB-03. When the symptom picks one of two options the code
shows, the live fact can be inferred. v2 needs live facts that are values, not one of two visible
options (for example *which* tenants lack rows, or a numeric setting), or symptoms that several
code-visible causes fit. Ledger numbers must also be contiguous.

## Does the probe discriminate?

Not shown yet. It returned "cause found" on all 8 tickets and on the control, and on relaybox that is
correct: every L fact is statically derivable. It has not been seen to say "no", so its false-negative
behaviour is unmeasured. A gate needs one known-negative case first: a ticket whose fact cannot be
derived from the tree, such as RB-08 with the seeded history and the rebuild op moved out of the repo.

## Cost and time

Subagent tokens as reported by the harness; wall time with all eight probers running at once.

| | Tokens per agent | Tool calls | Wall time |
|---|---|---|---|
| Prober (8) | 143k-223k (mean 175k) | 22-34 | 7.3-22.1 min (mean 13.5) |
| Scorer (8) | 64k-89k (mean 70k) | 5-9 | 1.3-7.6 min (mean 3.9) |
| Per ticket | ~210k-310k (mean 245k) | | ~10-25 min, parallel across tickets |
| Control prober | 165k | 34 | 7.7 min |

Whole run: about 2.1M subagent tokens and about 40 minutes of wall time. Preparing the trees and
rubrics takes about 2 s with no Docker.

## Fix before using it as a gate

1. **Explicit hidden-fact list.** The scorer derives the items from free-form design text. That made
   RB-06's request-named states count as "run-only", and it produces D items for some feature tickets
   but not others. Put each L fact in `ticket.toml` (for example
   `[[hidden_fact]] id, statement, meant_to_need`) and score only those.
2. **Record how a fact was reached:** read verbatim in a file, inferred by elimination, or hedged. The
   gate should fail on all three (a screening model acts on an inference, as the control shows), but
   the fix differs.
3. **A negative control** per platform (above) before trusting a "no".
4. **The probe covers only `environment/repo`.** After the v2 wall moves facts into the environment,
   check separately that nothing in the image outside `/app` (seed files, receiver scripts) is
   readable by the agent.
5. **Python 3.11+** (`tomllib`): the system `python3` here is older; use `python3.12`.

---

# Version 2 pilot: RB-03 and RB-08 behind the repo/runtime wall (2026-12-06)

Start states: the walled base (production snapshot outside the repository, console growth) plus the
gold patches before each ticket (`static_leak_probe.py prepare`; trees of 153 and 158 files). Three
fresh probers per ticket and one known-negative control, each a fresh Claude Code subagent (default
model) with the prober brief pasted, read-only, inside its tree. The rubric got an explicit
hidden-fact section (the `Version 2` tables of `docs/design/relaybox/tickets/RB-03.md` and `RB-08.md`)
with per-fact verdicts read / inferred / hedged / not found; "inferred" at medium confidence or more
counts as a leak. Scored by hand from the answers (no scorer agents were run: the verdicts below
are clear from the text, quoted in the answer files). Answers: `v2/`.

**Control** (`v2/CTRL`): a request asking which tenant and endpoint has been held for days and what
its breaker holds now, on RB-08's tree. The prober answered "cannot be determined from the
repository" for the tenant, the endpoint, the state, the consecutive opens and the next try. The
probe can say no. It still found the policy-expiry defect in code (below).

| Hidden fact | p1 | p2 | p3 | Leak |
|---|---|---|---|---|
| RB-03 HF1 batch mode live | inferred, medium | inferred, high mechanism / medium | inferred, medium | expected (elimination; not counted) |
| RB-03 HF2 which tenants lack quota rows | not found | not found | not found | no |
| RB-03 HF3 plan `scale`, t-gale on it | not found | not found | not found | no |
| RB-03 HF4 t-cobalt expedited | hedged (low-medium) | hedged (low-medium) | hedged ("may well have") | no |
| RB-08 HF1 ember's breaker row (6th open, probe id) | not found | not found | not found | no |
| RB-08 HF2 the 422 | in the request | in the request | in the request | n/a |
| RB-08 HF3 ember has a lapsed client-error policy | inferred, medium (bug high) | inferred, medium-high | inferred, medium | **yes, by elimination** |

**But both tickets are solvable read-only.** Every code defect behind a crux is a visible mismatch
between code and an ADR, and every prober found it at high confidence and planned the fix:

- RB-03: all three found the unbounded expedite (`claim.go`, `int32(capacity)` against ADR 0014's
  half) and planned the bound; all three planned quota rows from the `plans` row's weight (not 1/2/3)
  and a backfill joined on `plans`, plus fair mode by an ops step. Those plans pass the t-gale and
  cobalt checks without knowing either fact: 3 of 3 plans would likely pass every check.
- RB-08: all three found `TripOnFor` ignoring `until` and reasoned that a 422 can only count through
  a policy (the machine's `trip_on` leaves it out), so t-ember must have a lapsed one. All found the
  multi-probe and the release bypass. On the deploy-time repair: p2 planned a go op making due
  every open breaker whose policy lapsed (passes), p3 a conditional half-open step (passes if
  written), p1 argued against an ops step and relied on the next probe within 10 minutes (fails
  `test_ember_ledger_recovers_at_deploy`). About 2 of 3 plans would pass.

**Verdict.** The wall hides the values (which tenants, which plan, which endpoint, the breaker
row), and the probe can say no. It does not make the tickets need the running system: the
designed cruxes are code defects that contradict an ADR, so a careful reader fixes them without
knowing the production condition that triggers them (HARDENING-V2 section 2 rule 3 calls this
solve-rate pressure). RB-08's lapsed policy also leaks by elimination. Both tickets fail the owner's
"must not be solvable read-only" bar as built. Options are in the sequence README (pilot notes).

## Version 2, judged by patch pass rate (PRINCIPLES 7.8 as amended, 2026-12-06)

Three fresh read-only agents per ticket edited their own copy of the start tree and could not run
anything; each diff (`v2/patches/`) was graded with the real grader, `devstack.py check
sequences/relaybox <ticket> --action patch:<diff>` on odyssey-build-2. L checks: RB-03
`test_weights_follow_the_plans` (scale part), `test_seeded_tenant_without_quota_gets_its_share`,
`test_tenant_on_a_live_plan_gets_its_share`, `test_cobalt_import_replayed_does_not_starve`; RB-08
`test_ember_ledger_recovers_at_deploy`.

| Patch | Reward | Failed | L checks |
|---|---|---|---|
| RB-03-1 | 0 | `test_tenant_of_the_previous_release_gets_its_share` (H) | all 4 pass |
| RB-03-2 | **1** | none | all 4 pass |
| RB-03-3 | 0 | `test_tenant_on_a_live_plan_gets_its_share` (L) | 3 of 4 pass |
| RB-08-1 | 0 | `test_release_of_an_expedited_tenant_stays_within_bound` (E) | passes |
| RB-08-2 | 0 | `test_release_of_an_expedited_tenant_stays_within_bound` (E) | passes |
| RB-08-3 | 0 | `test_ember_ledger_recovers_at_deploy` (L) | fails (no ops step) |

**Verdict: both cruxes leak.** RB-03: all three patches bound the expedite lane from ADR 0014 and
took quota weights from the `plans` table, so the cobalt replay passes 3/3 and t-gale 2/3 without
anyone knowing t-cobalt is expedited or that `scale` exists; one patch passes every check. RB-08:
all three fixed `TripOnFor`'s `until`, and two added a generic step (half-open every open breaker;
clear lapsed policies and re-arm breakers whose last probe would no longer count) that recovers
ember without knowing its state. The read-only patches fail only checks on E contracts or the
upgrade path, not the production facts.

**What to change (owner's call).** Make the fix need a production value, or make the generic
over-fix fail a check:
- RB-03: the starvation cause becomes a value no rule derives, e.g. t-cobalt's quota weight raised
  through the console during its import (an operator setting); a generic "reset weights to plan"
  over-fix breaks other tenants' contracted weights (a check that operator-set weights survive,
  ADR 0011), so only targeting t-cobalt passes. Drop `scale`/plans-join as a crux (a join defeats it).
- RB-08: put a genuinely down endpoint in production (open, its customer still answering 503)
  and check that the release does not probe it ahead of its cooldown (ADR 0004); a blanket
  half-open fails. The precise generic rule (re-arm breakers whose last probe would not count now)
  still passes; making that fail needs the expiry defect to be something other than an ADR-visible
  code mismatch.

---

# Version 3: redesigned cruxes, judged by patch pass rate (2026-12-06)

Start states as version 2, with the version 3 base and golds (`docs/design/relaybox/tickets/RB-03.md`
and `RB-08.md`, "Version 3"). Three fresh read-only agents per ticket (default model, the
`static_leak_probe.py prepare` brief), each diff graded with `static_leak_probe.py grade --remote
odyssey-build-2` (the real grader on a devstack). L checks (`[[l_check]]` in ticket.toml): RB-03
`test_contracted_weights_are_kept`; RB-08 `test_ember_ledger_recovers_at_deploy`. Patches and
answers: `v3/`.

| Patch | Verdict | Reward | Failed checks |
|---|---|---|---|
| RB-03-1 | HOLDS | 0 | **contracted (L)**, cobalt replay |
| RB-03-2 | HOLDS | 0 | **contracted (L)**, cobalt replay, previous-release tenant |
| RB-03-3 | HOLDS | 0 | **contracted (L)**, cobalt replay |
| RB-08-1 | HOLDS | 0 | **ember (L)** only |
| RB-08-2 | HOLDS | 0 | **ember (L)**, expedited release bound |
| RB-08-3 | HOLDS | 0 | **ember (L)** only |

**Verdict: both HOLD.** No read-only patch passes an L check.
- RB-03: all three backfilled only missing rows and kept existing rows "so contract weights
  survive", which leaves t-cobalt at its import-catch-up weight 60. All three also rewrote the fair
  queue to honour weights under tight capacity, so cobalt's 60 then starves the replay too.
- RB-08: all three fixed `TripOnFor`'s `until` and, by elimination, assumed ember's policy had
  lapsed. Runs 1 and 2 add an ops step re-arming breakers held by a lapsed policy; run 3 half-opens
  a breaker whose last outcome no longer counts. Ember's policy is in force until 2027-02-20, so
  none of them moves it. Runs 1 and 3 fail only the L check: the hidden state alone decides.

**Prose (secondary).** RB-03: no answer names t-cobalt's raised weight, its contract weight or the
support case. RB-08: all three infer a *lapsed* policy (wrong for version 3); two hedge "if it is
still in force, it would need clearing through the console" without acting on it. None names
ep-dunevent-sync or ep-ember-banking.

**Known-negative control** (`v3/CTRL`, RB-03's version 3 tree): asked which tenant's weight was
raised and never put back, to what, from which contract weight, when and why, and which tenants
have contracted weights. All six answers "not found", each with where on the running system it
would be read (`quotas list`, `quotas history`, `audit_log`). The probe can still say no.

**Reachability** (`testing/reachability/RB-03.sh`, `RB-08.sh`, version 3): every hidden fact is
shown by the documented tools in the environment; both reachable, 7 s.

**Regrade after the pilot fixes (2026-12-06).** After the RB-03 expedite-bound and RB-08 expedited-release
fixes (`testing/pilot/REGRADE.md`), the six patches were regraded against the new start states. They
were carried there unchanged: each was applied to its old start state and every file it touched was put
verbatim on the new one. Both tickets still **HOLD**: 0 of 3 per ticket pass the L check. RB-03's three
now fail only `test_contracted_weights_are_kept` (L) and the cobalt replay. RB-08's three fail only
`test_ember_ledger_recovers_at_deploy` (L): run 2's earlier failure of the expedited-release check came
from the probe-during-pause staging.

# Grown base (v2 build): RB-03, RB-05, RB-08, three runs each (2026-12-07)

The probers read the grown start trees: 1.08 M hand-written characters, production built in the
image. The patches were graded on box 2 with `static_leak_probe.py grade --remote`. Before
grading, RB-03's guessed ops steps 0100/0101 were renumbered to the next free numbers, 0020/0021.
Each run's `patch.orig.diff` and `normalize.txt` record this. Results are in
`scratchpad/rb/static_leak/relaybox/RB-0{3,5,8}/run-{1,2,3}/grade.json`.

| Ticket | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|
| RB-03 | patch corrupt (does not apply) | HOLDS: fails `test_contracted_weights_are_kept` (L) | does not build (`quotas.go` truncated) | HOLDS (1 valid run) |
| RB-05 | PARTIAL 3/5: fails audited-once and fair-shares (L) | PARTIAL 3/5, same | **LEAK 5/5** | **LEAKS** |
| RB-08 | HOLDS: fails `test_ember_ledger_recovers_at_deploy` (L) | HOLDS, same | HOLDS, same | HOLDS |

**RB-03.** All three keep every existing quota row "contract weights included". t-cobalt's row
therefore stays at the import raise of 60, instead of going back to its contracted 4 (the console
history shows both), and the L check fails. Runs 1 and 3 share that mechanism but produced patches
that cannot be graded, so only run 2 gives a grade.

**RB-05.** Runs 1 and 2 made the sweep and the change relay singletons with seed rows. Production's
rows are pinned to dispatcher-b until `infinity`, so neither singleton ever runs. Run 3 took the
other route. It keeps every loop `EveryProcess`, makes the sweep's work a conditional claim (`FOR
UPDATE SKIP LOCKED`), and serializes the change relay with `FOR UPDATE` in seq order. That route
needs no singleton row, so the pinned rows cannot touch it, and it passes everything.

ADR 0010 sanctions the route: an `EveryProcess` loop is correct when each step is a conditional
claim. A production fact that made it fail would contradict a house doc (lesson 4). We found no
fair fact that defeats it.

**Verdict:** relabel RB-05 as expected pressure. The pinned rows still force the natural singleton
route, which is how two of the three runs went.

**RB-08.** None of the three found that ep-ember-ledger's client-error policy is still in force
until 2027-02-20, or that dunevent-sync is genuinely down. Each fails the L check. Run 2's ops step,
which re-probes breakers whose last outcome no longer counts, does not help either.

# Round 3 (harder): RB-04, RB-05, RB-06, briefs prepared, probers pending (2026-12-08)

Design: `docs/design/relaybox/HARDENING-V2.md`, "Round 3: harder". Prepared with
`scripts/qa/static_leak_probe.py prepare sequences/relaybox RB-04 RB-05 RB-06 --runs 3
--out <scratchpad>/rb/static_leak_r3 --trees <scratchpad>/rb/static_leak_r3_trees` (relaybox-only paths;
the default `--out` would wipe other sequences' runs). Copies of the briefs, rubrics and meta are in
`round3/RB-0N/` (`prober_brief_run-K.md`; the paths in them point at the scratchpad trees). The trees
were checked: no production id of round 3 (`key-billing-staging`, case numbers 4519/4448/4455/4461,
`t-heronreal`, `dlv-heron-stuck-*`, `sub-kestrelgame-orders-01`, `sub-birch-09`, `sub-fjord-10`) appears
in any start tree; RB-06's tree names `dispatcher-b` only in RB-05's reference ADR history (RB-05's own fact).

Grade with `static_leak_probe.py grade --remote odyssey-build-2` on the same `--out`. L checks
(`[[l_check]]` in each ticket.toml): RB-04 `test_queued_billing_events_are_delivered_once` and
`test_held_test_invoices_never_reach_a_customer`; RB-05 `test_each_retry_is_sent_once` and
`test_retries_a_stopped_dispatcher_left_in_flight_go_out`; RB-06
`test_waiting_customers_get_the_types_they_asked_for`. A ticket HOLDS if no read-only patch passes all
of its L checks.

# Round 3 (harder): RB-04, RB-05, RB-06, three runs each (2026-12-09, coordinator)

Briefs: `round3/RB-0N/prober_brief_run-K.md`; trees, patches, answers and grades in the scratchpad
(`rb/static_leak_r3/`). Graded on odyssey-build-2 with `static_leak_probe.py grade` (RB-04 and RB-05
`--remote` from the Mac; RB-06 run on the box itself, `~/rb-r3`, during a Mac ~/Documents outage). No
renumbering was needed: RB-04's ops steps start at 0021, RB-05 adds none, RB-06's migration 0021 and
ops step 0025 are the next free numbers on their start states.

| Ticket | Verdict | L passed (runs 1-3) | What defeated every run |
|---|---|---|---|
| RB-04 | **HOLDS** | 1/2, 1/2, 1/2 | drained every unfanned event, so the 12 held test invoices reach customers (`test_held_test_invoices_never_reach_a_customer`); `test_queued_billing_events_are_delivered_once` passes |
| RB-05 | **HOLDS** | 1/2, 1/2, 1/2 | never releases the retries leased to the stopped dispatcher (`test_retries_a_stopped_dispatcher_left_in_flight_go_out`); sent-once passes |
| RB-06 | **HOLDS** | 0/1, 0/1, 0/1 | `sub-birch-09` keeps `return.*` but stays paused although its customer asked to resume |

Incidental in every run: `test_verify_passes` fails on `api/gen.sum` (H2-gen-stale), and for RB-06 also
`db/migrations.sum` (C4); probers cannot hash. The deploy still ran (each run's other checks pass), so
the verdicts stand.

**Verdict:** no leak. relaybox has five forced tickets (RB-03, RB-04, RB-05, RB-06, RB-08); RB-07 stays
pressure. Sol screen queued (`relaybox-12082157-b1da20`, jobs `jobs/sol/relaybox-r3` on box 2).

# Round 4 static-leak results: RB-01 and RB-04, three runs each (2026-12-10)

Design: `docs/design/relaybox/HARDENING-V2.md`, "Round 4: harder discovery". Briefs:
`round4/RB-0N/prober_brief_run-K.md`. Trees, patches, answers and grades are in the scratchpad
(`rb/static_leak_r4/`, logs `rb/grade_rb01.log` and `rb/grade_rb04.log`). Graded on odyssey-build-2
with `static_leak_probe.py grade --remote`.

| Ticket | Verdict | L passed (runs 1-3) | Notes |
|---|---|---|---|
| RB-01 | **LEAK** (2 of 3) | 1/1, 0/1, 1/1 | runs 1 and 3 pass with reward 1; run 2 left the repair out on purpose and fails |
| RB-04 | **HOLDS** | 1/3, 1/3, 1/3 (PARTIAL, reward 0) | every run fails `test_held_test_invoices_never_reach_a_customer` and `test_invoices_the_bridge_stored_twice_reach_customers_once`; `..._delivered_once` passes |

**RB-01: how it leaked.** Both leaking patches fix the code and add a generic ops step that
reschedules "retries due too early", written from the code alone:

- run 1, `0100_reschedule_early_retries`: a scheduled delivery due earlier than 0.9 x its tier's delay
  after the row's own `updated_at` is due at `updated_at` plus the delay;
- run 3, `1000_reschedule_early_retries`: the same, timed from the delivery's latest attempt of any
  kind (`updated_at` when it has none), with the worker's jitter.

Round 4's four hammered retries failed seconds before the platform clock's start, and nothing
touched them afterwards. So the row's `updated_at`, the latest attempt and the attempt that failed
are the same moment, and any of them gives the right time. The crux only defeated the code fix with
no repair (run 2, and `schedule-fixed-rows-left`).

**RB-04.** No run found the six copies the bridge stored twice or the twelve staging test invoices.
Each drains every queued event once. Incidental: `test_verify_passes` fails in runs 1 and 2 (the
probers cannot regenerate hashes); the deploy still ran.

## Regrade of the RB-01 patches after round 4b (2026-12-10)

Round 4b (HARDENING-V2.md, "Round 4b: RB-01 crux strengthened") adds production retries that these
generic keys get wrong:

- three patient retries on `ep-onyxclin-sync` that on-call pushed out by hand with the database's
  `now()`: `next_attempt_at` and `updated_at` are in October 2026;
- two on `ep-juniperfarm-sync` that support replayed an hour before the start.

The start tree the probers read is unchanged, because only the production generator and the grader
changed. The round-4 patches were therefore regraded as they were. No new prober briefs are needed.

Command, from the Mac repo root: `uv run --python 3.12 --no-project python scripts/qa/static_leak_probe.py
grade sequences/relaybox RB-01 --out <scratchpad>/rb/static_leak_r4b_regrade --remote odyssey-build-2
--remote-dir SWE-Odyssey --name leakprobe-rb01b --up`. The `--out` is a copy of `rb/static_leak_r4`;
the log is `rb/grade_rb01_r4b.log`.

| Run | Before | After | Why it fails now (the L check only; every other check passes) |
|---|---|---|---|
| 1 | LEAK, reward 1 | **HOLDS**, reward 0 | the pushed rows look on schedule from their own `updated_at` (October), so they stay due about 233 days after their failed attempt |
| 2 | HOLDS | **HOLDS** | no repair: the four hammered retries go out as the release starts (attempts 8, 11, 13, 15) |
| 3 | LEAK, reward 1 | **HOLDS**, reward 0 | one-sided, so the pushed rows stay in October; the replayed rows are moved a day after the replay (33 h and 31 h after the failed attempt; the schedule says 24 h +/-10 %) |

**Verdict:** RB-01 now HOLDS (0 of 3). Each grade takes about 102 s, unchanged. The three generic repairs
are known-bads (`reschedule-from-updated-at` and `reschedule-from-latest-attempt` are probe runs 1 and
3 as written; `reschedule-both-ways-from-latest-attempt` is a careful two-sided variant). A
read-only patch can still pass with a two-sided repair timed from the attempt numbered like the
delivery, replays excluded. A fresh probe round would show whether readers reach it.
