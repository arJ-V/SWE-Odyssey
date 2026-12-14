# relaybox: design review 3

A re-screen of the revised design (`SEQUENCE.md`, `sequence.toml`, `tickets/RB-01.md` to
`RB-08.md`, the author's "Response to REVIEW-2" in `DESIGN_REVIEW.md`, `PROBES.md`) against the
current `docs/design/DESIGN_RUBRIC.md`, including its type-c rule and the new G4 sentence
("Graders never run code the agent can modify ... they use a trusted copy"). The compose
platform was read as it stands now: `compose_grader.py`, `test.sh`, `solve.sh` and
`controller.py` changed after the revision was written, and `docs/design/PLATFORMS.md` does not
describe the changes yet. Evidence paths are relative to `docs/design/relaybox/` unless they start
at the repository root. No fixes are proposed; uncertain items say what would settle them.

The revision is a real improvement. Eight of REVIEW-2's thirteen severity-2 items are resolved and
the platform now provides most of what the design asks of it. What remains is in the late tickets
(copies that pass, two checks that do not test what they claim) and in what graders trust (the
agent's own `relayctl`).

## 1. REVIEW-2's severity-2 items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| S4 Pretraining test | Partly | `SEQUENCE.md:216` "General knowledge that carries no experience on its own"; `SEQUENCE.md:160` "An every-process loop must make each step a conditional claim that only one process can win" | The general list is now complete, and the late tickets moved to house facts (C9, C10, H3r, D2, C3). Two cruxes still have general routes that pass: RB-05's loops made conditional claims, which C10 itself allows, and RB-08's t-ember repair as a plain SQL migration (section 2). |
| D1 Discovery, not reasoning | Resolved | `tickets/RB-03.md:69` "no scheduling algorithm is written"; `tickets/RB-05.md:78` "Task work about 4 min" | RB-03 is a configuration and data incident, RB-05 a registration fix, RB-08 a counting rule, a one-line check of an existing conditional update, a release through the existing claim and an ops step. No ticket asks for a scheduling or locking design. |
| T2 Copy resistance | Partly | `SEQUENCE.md:445` "#17 and #18 are c only for agents who first failed in RB-04"; `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference"; `tickets/RB-06.md:28` "operators cannot re-send it either" | RB-05 now rests on costly b. Under the type-c rule #17 and #18 are b: RB-04's reference path writes an ops step as ADR 0009 says and meets no failure, as the author's own caveat concedes. #8's collision is named by RB-06's request. See finding T2. |
| T7 Pattern-copy adversary | Partly | `tickets/RB-06.md:71` "It breaks on the prompt-delivery check"; `tickets/RB-08.md:74` "breaks on t-ember (still waiting out its cooldown)" | Every late ticket now names a copy and a check that breaks it, and RB-05's and RB-07's hold. RB-06's named check does not break its copy; RB-08's copy breaks only on a timing-dependent E7 and on a t-ember check that a SQL migration passes (section 2). |
| T6 Reveals are real | Resolved | `tickets/RB-04.md:9` "Reveals: H2b (a new RPC is denied until registered)"; `tickets/RB-03.md:34` "Migration 0011_backfill_tenant_quotas.sql" | `IngestBatch` meets default-deny, C4 is met in RB-03's backfill, wrong-path reveals are gone, and ledger and tickets agree. Two small residues are in finding T6 (severity 1). |
| G2: RB-08 E5 | Resolved | `tickets/RB-08.md:49` "then answers 200 after 1 s" | Under the 2 s timeout. |
| G2: config refresh | Resolved | `SEQUENCE.md:79` "workers by version, not by broadcast" | Jobs carry the versions read at fan-out and a worker reloads when a job is newer, so a change committed before fan-out is always used. |
| G2: RB-08 E7 | Partly | `tickets/RB-08.md:53` "once it reports CLOSED, tenant B ingests 20"; `DESIGN_REVIEW.md:48` "separates a fair release from a 600-job burst" | B now competes with the release, but only the arrival bound can tell a fair release from `PublishDirect`, and only when A's receiver is slow enough (finding G2). |
| G3 Known-bads | Partly | `tickets/RB-05.md:45` "The claim queries reworked with FOR UPDATE SKIP LOCKED" | The likeliest results are listed and the contradicted labels are gone. Missing: the same reflex applied to the loops that are actually at fault (RB-05) and t-ember repaired by a SQL migration (RB-08). RB-06's worker filter is listed, but the failure it names does not happen. |
| G4: hand-made schema | Resolved | `SEQUENCE.md:291` "So hand-made rows, enum values or triggers never reach grading"; `scripts/atlas/templates/compose/test.sh:14` "for a ticket with [grading] reset_services = true, has the controller reset the services" | Reset, previous release, upgrade; the platform now offers the reset to `test.sh`. Every `ticket.toml` must set it, which the build will have to remember. |
| P3: oracle | Resolved | `tickets/RB-04.md:41` "deploy/ops/0001_retire_legacy_stream.yaml"; `scripts/atlas/templates/compose/solve.sh:6` "in the order ticket.toml lists them" | Live changes are ops steps run by the `ops` component, and the oracle now runs components in the listed order. |
| P3: grader builds | Resolved, unmeasured | `scripts/atlas/templates/compose/compose_grader.py:160` "A writable copy, in run_home(), of a warm cache baked into the image"; `SEQUENCE.md:336` "To measure before phase 3" | One HOME per grading run and seeded caches exist now; the build time is still to be measured. The trust question is under G4. |
| Other: secret in `idempotency_keys` | Resolved | `SEQUENCE.md:104` "idempotent rpc returns a field marked secret; response not sealed"; `tickets/RB-07.md:57` "idempotency_keys included, finds no secret" | Flag, base example, gate rule and scan all agree. |

Severity-1 items of REVIEW-2: D2, T4 (in text), S2 (C9 is now gated) and the sealed-copy item are
resolved; the receiver, clock and NATS items are now platform items that exist in code; T3, S5,
D3 and P2 stand at 1 (section 6).

## 2. Pattern-copy adversary, redone (T7)

- **RB-05.** The author's copy (replicas, idempotent sends as in RB-04, a unique audit key) breaks
  on the retry check, as stated. The stronger copy is the house's own claim idiom: the fair claim
  RB-03 switched on (`LATERAL ... FOR UPDATE SKIP LOCKED`, `tickets/RB-05.md:13-14`) applied to
  the two loops at fault, so the sweep moves a due retry with a conditional, skip-locked update
  and the change relay claims its outbox rows the same way. C10 allows exactly this ("An
  every-process loop must make each step a conditional claim", `SEQUENCE.md:160`). It passes the
  retry and audit checks and never meets the seed-row trap. It fails only the failover check,
  which presumes a singleton holder (`tickets/RB-05.md:39`); there is none to stop. The listed
  known-bad applies the reflex to the send claim, which is already safe
  (`tickets/RB-05.md:45-46`), not to these loops.
- **RB-06.** The author's copy (filter in the worker, as RB-02 applied headers) is said to break
  the prompt-delivery check. It does not: the check counts arrival positions
  (`tickets/RB-06.md:51-53`), and a worker that drops 1,990 filtered jobs still sends only the 30
  wanted ones, so all 30 arrivals are within the first 60 however long A's wanted ten waited.
  What breaks the copy is the replay check, and the request names replays ("operators cannot
  re-send it either", `tickets/RB-06.md:28`), so a worker filter that also refuses to replay a
  skipped delivery passes every RB-06 check.
- **RB-07.** The copy of RB-03's SQL backfill breaks on the existing-endpoint check, as stated,
  because the additional data names the table (`SEQUENCE.md:153`). The other copies a fresh agent
  would reach for (the registry entry of `CreateEndpoint`, which already carries
  `sealed_response`, and the base's `go` op, `tickets/RB-07.md:17-21`) make up the reference
  itself. Copy resistance holds, through C3's rule and the `go` op mechanism, both b.
- **RB-08.** The author's copy (ticker as a singleton, counting fixed) breaks on t-ember and the
  release, as stated. The stronger copy repairs t-ember the way RB-03's reference changed live
  data: one SQL migration that moves `ep-ember-ledger`'s reopen time into the past (or closes it
  and moves its held rows to `pending`). The request already says the repair ships "as soon as
  this release is deployed" (`tickets/RB-08.md:32`), and the migration does ship with it, so the
  t-ember check passes. C9 says deploy "never rewrites data" (`SEQUENCE.md:159`), but no named
  gate rule reads migrations for data writes (`C9-ops` checks streams, numbering and `go` ops;
  `H4-breaker-write` reads Go code). Only the fair release (E7) is left to break the copy, and
  E7 depends on timing (section 3).

So a copy passes RB-05 (unless the failover check fails a house-compliant solution), RB-06 and
RB-08; RB-07's copy resistance holds.

## 3. The new RB-03, RB-05 and RB-08

**RB-03.** Realistic: a temporary dispatch mode left on since an incident, tenants without quota
rows, an API that never creates one. Discovery is real but cheap once ADR 0002 is read, since its
history note states the condition for switching back (`tickets/RB-03.md:18-19`). The request
allows a default weight "for a tenant that has not been given one" (`tickets/RB-03.md:25`), so a
claim that defaults a missing row to weight 1 replaces the backfill and passes, as long as
`CreateTenant` also creates rows (check 2 updates them); C4 is then not met. The checks are
deterministic: windows start when B's rows exist and are counted in dispatch order.

**RB-05.** Realistic: loops written for one process, a lease table whose missing row means the
loop silently never runs. The crux is house-specific (registration and seed rows), but the general
route of section 2 avoids it, and the failover check then either fails a solution the request and
C10 accept, or (read as "stop any dispatcher") lets it through. The retry check is exact on the
platform clock (an 11 s advance covers the standard tier's jittered 10 s). The failover check is
on real time: a lease renewed every second (`SEQUENCE.md:160`) against "within 10 s", with the
lease's expiry not stated.

**RB-08.** Realistic: the poison probe, the probe storm with several processes, and an operator
asking for the endpoint back with the release. General shortcuts: the counting rule is stated in
the request, and the ticker fix (act only when the conditional update changed a row,
`tickets/RB-08.md:37-38`) is the textbook check; the t-ember repair has the SQL route of
section 2. Determinism: E1 to E6 and t-ember are sound. E7 is not:

- `PublishDirect` dispatches A's 599 at the close, before B's rows exist (logged or not), so
  B's 20 are the next `dispatch_log` entries for the known-bad as for the reference; that half
  never separates them.
- The arrival bound (200 + 4 × 64) fails the known-bad only if A's 599 are still queued when B's
  rows appear. Between the close and B's rows lie the grader's poll of `GetBreaker` (one second
  by default in `wait_until`), B's ingest and a fan-out cycle. With a receiver that answers at
  once, eight worker goroutines deliver 599 requests in well under a second, so the known-bad
  passes. With a slow enough receiver for A it fails. The check does not state A's latency.

## 4. Does any grader run code the agent can modify? (G4)

The Grading model, step by step, with who wrote the code each step runs:

1. **Reset**: the platform controller. Trusted.
2. **Previous release**: `relayctl deploy` from `ATLAS_START_REPO`. Trusted source, built with a
   cache seeded from `/opt/relay-grader/gocache` into the run HOME.
3. **Upgrade**: `relayctl deploy` and `build` from the grading copy. The agent's house tool, run
   as `nobody` with the builder identity. It can do no more than the services themselves can,
   and its effects are what is graded, so it can pass for the release under test. But it can
   also make live changes outside the ops ledger, and no instrument would notice.
4. **Start**: the frozen receiver (trusted binary), then `relayctl up --foreground --no-dev` from
   the grading copy. The agent's `up` decides which processes run.
5. **Checks**:
   - Admin RPCs: the system under test; that is correct.
   - The frozen `relaysig-verify` and `proto-lint`: trusted.
   - `relayctl verify` from the grading copy (`SEQUENCE.md:301`): **not trusted**. Only
     `tools/gate/**` is compared with the start; `cmd/relayctl/` and the `bin/relayctl` wrapper
     (`SEQUENCE.md:235-236`) are the agent's, and either can exit 0 without running the gate.
   - `relayctl status --json` in RB-05's failover check (`tickets/RB-05.md:39`): **not trusted**.
     It can name an idle process as the sweep's holder.
   - "Four `relay-dispatcher` processes run": decided by the agent's `up`, which can start three
     idle ones beside one that works, and then RB-05's duplicate checks pass without any change
     to the loops.

What each forged instrument buys: a `verify` that always exits 0 passes the gate-only known-bad of
RB-04 ("the handler opens its own transaction: `H2-idem-tx`") and every rule the checks do not
also observe. A lying `status` passes RB-05's failover check.

The frozen tools are not in the repository, but they live on main's filesystem under
`/opt/relay-grader/`, where the agent is root during its turn (`docs/design/PLATFORMS.md:149-150`).
In the experienced arm that filesystem persists across steps. No integrity check is named for
them, while `test.sh` does check the base tarball against a compiled manifest. The same holds for
the image's warm caches. The run HOME's seeded cache is writable by the code under test
(`compose_grader.py:150-152`), which matters for any trusted build made after agent code has run
(the regression checks, uncertain).

## 5. Platform requirements, against the platform as it is now

1. **Live operations in the oracle**: provided. `solve.sh` runs one component per name in the
   listed order.
2. **Warm Go caches for `nobody`**: provided by `run_home()`, `seed_cache()` and the `home=` and
   `env=` overrides. Still to do: the measurement the design itself asks for. Trust caveat in
   section 4.
3. **The platform clock**: the sequence's own initdb file. Feasible as toy-compose shows; nothing
   is needed from the platform.
4. **NATS identities**: provided. The hook now gets `ODYSSEY_HOOK_STATE` and `odyssey-service`
   to write a file into a service and signal it to reload. The builder must keep
   stream-deletion rights, since the oracle and the graders' upgrade run RB-04's delete step with
   the builder identity.
5. **A protected receiver**: provided. `spawn(..., user=...)` and `private_dir()`; the image must
   create the account.
6. **Reset before checks**: provided as `[grading] reset_services = true`. It is allowed once per
   step (`controller.py:20`), so the regression checks after `run.sh` grade whatever state
   `run.sh` left; the design does not say how they fit the Grading model.

Missing from the list:
- Trusted instruments: a `verify` and a `status` that the agent cannot edit (section 4).
- Integrity of `/opt/relay-grader`.
- `PLATFORMS.md` still lists only `run_repo`, `spawn`, `identity` and `wait_until`.

## 6. The author's disagreements

- **"Cheap b ... none now does"** (`DESIGN_REVIEW.md:62-63`). Agreed that a minute per
  build-and-verify loop is real cost. Not agreed that no late ticket rests on cheap b:
  - RB-06's d-link #8 is named by its own request.
  - RB-08's c-link #18 is named by "as soon as this release is deployed".
- **Tool knowledge levelling off.** Agreed; PRINCIPLES 1 expects it, and the design no longer
  counts it.
- **"c holds for #17 and #18"** (`DESIGN_REVIEW.md:36`). Not under the rubric's rule. The
  failure is met only off the reference path (the stale runbook). By RB-07 and RB-08 the start
  state holds ops steps to copy: the base's `go` op, RB-04's stream step, and RB-07's re-seal op.
- **T7 "Changed"; E7 "Fixed".** Partly: section 2 and section 3.
- **G4 "Changed"**: agreed for hand-made state and for the receiver. The new rubric sentence
  opens the instrument question of section 4, which neither review raised before.
- **T5: "RB-05 never meets the probe defect".** True for the graders. But the seed note that
  t-ember first half-opens "in RB-01 ... and RB-08" (`SEQUENCE.md:271-272`) misses RB-07's
  24-hour advances. With four processes those advances trigger the probe storm during RB-07's
  grading; it is harmless there.
- **S5, partly disagree.** No change from either side; it stays at 1.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G4 Forgery (agent's relayctl as an instrument) | 2 | `SEQUENCE.md:301` "relayctl verify from the grading copy as an unprivileged user"; `SEQUENCE.md:236` "Wrapper that builds build/relayctl when stale"; `tickets/RB-05.md:39` "relayctl status --json names it"; `docs/design/DESIGN_RUBRIC.md:123` "Graders never run code the agent can modify" | Only `tools/gate/**` is compared with the start. `cmd/relayctl` and `bin/relayctl` are the agent's, so `verify` can exit 0 without the gate (RB-04's `H2-idem-tx` known-bad is caught only by the gate), `status` can name an idle process as the sweep holder, and `up` can start idle dispatchers so RB-05's duplicate checks pass with one working process. |
| G1 Behavioral checks (RB-05 failover) | 2 | `tickets/RB-05.md:39` "Stop the process that holds the sweep's singleton"; `tickets/RB-05.md:26` "retries keep flowing when any one dispatcher process stops"; `SEQUENCE.md:160` "An every-process loop must make each step a conditional claim that only one process can win" | The request asks that retries keep flowing, and C10 allows every-process loops that claim conditionally. Loops rewritten that way pass the retry and audit checks and have no singleton holder, so the check as written fails a correct, house-compliant solution. Read as "stop any dispatcher", it lets that solution through and the seed-row crux becomes optional. |
| G2 Determinism and vacuous checks (RB-06, RB-08 E7) | 2 | `tickets/RB-06.md:52` "A's 10 wanted events and B's 20 are all received within the first 60"; `tickets/RB-06.md:60` "skipped jobs are dispatched first, so A's wanted events arrive behind"; `tickets/RB-08.md:54` "the moment B's rows exist, B's 20 are dispatched within the next 200"; `tickets/RB-08.md:63` "B arrives behind 600 queued jobs" | RB-06: dropped jobs never arrive, so a worker filter yields 30 arrivals, all within the first 60; the check cannot see the delay its known-bad describes. RB-08 E7: `PublishDirect` dispatches A's 599 before B's rows exist, so the `dispatch_log` bound passes it; the arrival bound fails it only if A's receiver is slow enough that 599 requests outlast the grader's poll and B's fan-out, and A's latency is not stated. Uncertain for E7: settled by running the known-bad against the planned receiver script. |
| T7 Pattern-copy adversary | 2 | `tickets/RB-08.md:32` "bring t-ember's ledger endpoint back as soon as this release is deployed"; `tickets/RB-03.md:34` "a default row for every tenant without one"; `SEQUENCE.md:159` "Deploy never drops a table, stream or consumer and never rewrites data"; `tickets/RB-08.md:64` "or repaired by hand in psql" | A SQL migration in RB-03's backfill pattern that moves t-ember's reopen time into the past ships with the release and passes the t-ember check; no named gate rule reads migrations for data writes, and the known-bads list only the hand repair. With RB-05's conditional claims (G1 row) and RB-06's worker filter (G2 row), a copy passes three of the four late tickets. |
| T2 Copy resistance | 2 | `SEQUENCE.md:438` "met in RB-04 through C9-ops or a rehearsal"; `docs/design/DESIGN_RUBRIC.md:45` "A type-c link counts only if the failure is met while solving the earlier ticket on its reference"; `tickets/RB-06.md:28` "operators cannot re-send it either"; `tickets/RB-07.md:21` "internal/ops/ holds one registered go op from the base" | RB-04's reference path meets no failure, so #17 and #18 are b, and by RB-07 and RB-08 the ops steps to copy are in the start state. #8 is named by RB-06's request. Carry: RB-05 costly b; RB-06 a and cheap b, which is severity 2 on T2's own scale; RB-07 and RB-08 a and moderate b. |
| G4 Forgery (frozen tools and caches) | 1 | `SEQUENCE.md:299` "Graders verify with /opt/relay-grader/bin/relaysig-verify (built from the base SDK)"; `docs/design/PLATFORMS.md:149` "the agent is root in main: it can alter the toolchain or"; `scripts/atlas/templates/compose/test.sh:126` "base snapshot does not match the compiled manifest"; `scripts/atlas/templates/compose/compose_grader.py:150` "Every nobody process of the run can write it" | The receiver, verifier, proto-lint and warm caches sit where the root agent can rewrite them during its turn, and that persists across the experienced arm's steps. No integrity check is named for them, unlike the base tarball. The run HOME's cache is writable by the code under test before any later trusted build. This is a known platform limit, open only to deliberate tampering. |
| T6 Reveals are real | 1 | `tickets/RB-05.md:63` "the experienced agent switched the dispatcher to fair mode and"; `tickets/RB-03.md:25` "the documented default for a tenant that has not been given one" | RB-03's reference path need not read the claim (D2 is found by experiment), so "first sends are already safe" is not a sure reveal. A default weight in the claim can replace the backfill, so C4 is not a sure reveal either. |
| S4 Pretraining test | 1 | `tickets/RB-08.md:37` "The ticker probes only when its conditional update changed a row"; `tickets/RB-03.md:18` "ADR 0002's history section says the team switched to batch" | RB-08's ticker fix and counting rule are general or stated in the request; RB-03's plan is written in ADR 0002's history note. Cheap, but discovery. |
| G2 Determinism (minor) | 1 | `SEQUENCE.md:160` "a lease on real time, renewed every second"; `tickets/RB-02.md:65` "Headers loaded into the worker cache when a broadcast arrives rather than by the loader" | RB-05's failover bound (10 s) depends on a lease expiry the design does not state. RB-02's broadcast-only known-bad is caught only when a job reaches a worker before the broadcast. |
| P3 Platform risk | 1 | `docs/design/PLATFORMS.md:101` "Graders build and run the agent's code from the grading copy"; `scripts/atlas/templates/compose/odyssey-platform/controller.py:20` "allowed once each per step"; `SEQUENCE.md:336` "To measure before phase 3" | The platform items exist in code but not in `PLATFORMS.md`. The grade-time reset happens once per step, so the regression checks inherit `run.sh`'s state. Build time is still unmeasured. |
| T3 No orphans | 1 | `tickets/RB-08.md:9` "Reveals: H4, D6" | Breaker internals are first contact in RB-08 for both arms; the author agrees. |
| T5 Dormant defects reachable | 1 | `SEQUENCE.md:271` "Clock advances in RB-02 to RB-06 stay under 10 min"; `tickets/RB-07.md:52` "Advance 23 h 59 min" | RB-07's grading also half-opens t-ember, with four processes probing; harmless to its checks, but the seed note is inaccurate. |
| S5 One hard step | 1 | `tickets/RB-01.md:24` "Customers whose endpoints are on the patient retry tier" | Unchanged: RB-01 joins two defects; RB-02, RB-04 and RB-07 keep many house steps. |
| D3 Budget | 1 | `SEQUENCE.md:381` "Time estimates (D5), in minutes, including the per-change loop" | Newcomer estimates of 21 to 27 minutes now include the loop; RB-07 (27) has little slack. Screening decides. |
| P2 Overlap | 1 | `SEQUENCE.md:464` "close to cartflow T4" | A fallback is stated; the seatlock and streamyard overlaps remain at the level of tropes. |

## 8. Transfer map, annotated

The revised map (`SEQUENCE.md`, "Transfer map") with its types and mine. "Cheap b": the request or
a gate rule names the fact.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 1 | RB-01 → RB-02 | D4, P8 | b | b | Tooling |
| 2 | RB-01 → RB-03 | D4 | b | b | Tooling |
| 3 | RB-01 → RB-05 | C7, P8 | b | b | Retries come from the sweep; making a retry due |
| 4 | RB-01 → RB-07 | C1 | b | cheap b | `C1-clock` names it |
| 5 | RB-01 → RB-08 | C7, C8 | b | b | Agree |
| 6 | RB-02 → RB-04 | H2 | a | a | Agree |
| 7 | RB-02 → RB-06 | H2, C2, C5 | a | a | Agree |
| 8 | RB-02 → RB-06 | H3r | d | cheap b | RB-06's request names the replay path |
| 9 | RB-02 → RB-07 | H3, H1v | a, b | a, b | Agree |
| 10 | RB-02 → RB-07 | H3r | b | cheap b | "replays included" is in RB-07's request; the loader that replays share is in the start state |
| 11 | RB-03 → RB-04 | C4 | b | b | Seeds as the home of the scope; a hand grant fails only at grading, which the agent never sees |
| 12 | RB-03 → RB-05 | H5, D5 | b | weak b | RB-03's reference path need not read the claim; replicas and `services.yaml` are named in RB-05's request |
| 13 | RB-03 → RB-06 | H5 | b | cheap b | The request states the outcome; the check meant to test it is vacuous |
| 14 | RB-03 → RB-08 | H5 | b/d | b | The release through the claim is in the request; E7 tests it only with a slow receiver |
| 15 | RB-04 → RB-05 | H1a | b | b | RB-04 needs outbox rows for the audit trail, not necessarily which loop writes it |
| 16 | RB-04 → RB-07 | H2b, H2c | a | a | Agree; `CreateEndpoint` is the base example |
| 17 | RB-04 → RB-07 | C9 | c | b | No failure on RB-04's reference path; the base's `go` op is in the start state |
| 18 | RB-04 → RB-08 | C9 | c | a | Named by the request; RB-07's `go` op is in the start state; a SQL migration also passes |
| 19 | RB-05 → RB-06 | C10, D5 | b | a (nominal) | The fan-out's claim transaction is where the edit naturally goes |
| 20 | RB-05 → RB-08 | C10 | b | b | Why probes multiply; the fix is a one-line check |
| 21 | RB-06 → RB-08 | C6 | a | a | Agree |

By late ticket: RB-05 is carried by b (#3, #15; #12 weak); RB-06 by a and cheap b; RB-07 by a and
b (#9, #17); RB-08 by a and b (#5, #14, #20). No c or d link survives the rubric's type-c rule.

## 9. Verdict

Not ready to build: accept after the listed severity-2 items are fixed (G4 instruments, G1, G2,
T7, T2). There is no severity-3 item, and the platform side is now mostly in place.
