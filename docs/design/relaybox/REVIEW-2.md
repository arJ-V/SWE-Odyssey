# relaybox: design review 2

An independent review of `SEQUENCE.md`, `sequence.toml` and `tickets/RB-01.md` to `RB-08.md`
against `docs/design/DESIGN_RUBRIC.md`. Also read: `docs/PRINCIPLES.md`; the sections "Difficulty",
"What a late ticket must cash in" and "Shared engineering baseline" of `docs/design/PORTFOLIO.md`;
`docs/design/REVIEW_PROTOCOL.md`; the compose platform (`docs/design/PLATFORMS.md`,
`scripts/atlas/platforms.py`, `scripts/atlas/templates/compose/`,
`scripts/atlas/testdata/toy-compose/`). The author's `DESIGN_REVIEW.md` was not opened until
sections 1 to 9 were written. Evidence paths are relative to `docs/design/relaybox/` unless they
start at the repository root. No fixes are proposed; each uncertain item says what would settle it.

One protocol fact runs through the transfer findings. The experienced agent's own code is
discarded between tickets: every ticket starts from the base plus the *reference* changes of the
earlier tickets (`docs/PRINCIPLES.md:47`). What the experienced agent carries is what it learned
about the system, not the code it wrote. Several links below are claimed on the second basis.

## 1. Pattern-copy adversary (T7)

For each late ticket: the solution a fresh agent gets by copying the nearest earlier reference
change in its start state, and the later constraint that breaks it.

- **RB-05.** Nearest change: RB-03's ranked claim (`row_number() OVER (PARTITION BY tenant_id ...)`,
  `quantum × weight` per tenant per cycle, no row locks; `tickets/RB-03.md:27-31`). Copy: append
  `FOR UPDATE SKIP LOCKED`. Postgres refuses it with an error naming the cause (P1), so the copy
  fails loudly, for both arms alike. The next step is ordinary Postgres practice: rank in a CTE,
  lock the chosen ids with `SKIP LOCKED` one query level up, update with a state re-check, and
  give the fan-out the same `SKIP LOCKED`. That passes the duplicate check and both fairness
  checks. It fails the stall check only if the 60 further events belong to the tenant whose 20
  deliveries the grader locks *and* 20 is at least that tenant's per-cycle quota, because
  rank-then-lock keeps choosing the locked rows and skipping them; `tickets/RB-05.md:41-43`
  states neither. It is not among the known-bads. The change relay, the third claim point, is in
  the reference (`tickets/RB-05.md:33`) but no check exercises it.
- **RB-06.** Nearest change: RB-02 (a new `Subscription` field; config loaded by the worker cache
  and applied in `Sender`). Copy: `event_types = 10`, gen and lock, a mask path, `pkg/apierr`
  validation, and the filter where RB-02 applied headers, in the worker. It breaks RB-03's dispatch
  share (2,000 `dispatch_log` entries for A instead of 10), the `SKIPPED` records (no such state;
  `RB001`) and the breaker if the worker reports the skip. But the request states the share and
  breaker constraints (`tickets/RB-06.md:27-28`), and the architecture says the dispatcher "fans
  each event out to the tenant's matching subscriptions" (`SEQUENCE.md:17-18`). A fresh agent who
  reads the request filters in `fanout.go`, where it meets the state guard and P3 for the first
  time, exactly as the experienced agent does. The copy is broken by constraints the ticket hands
  over, not by carried ones.
- **RB-07.** Nearest changes: RB-04 (registry entry with scope and `idempotent: true`; handler in
  `store.TxFrom(ctx)`) and RB-02 (a sealed, outboxed table; cache reload on a broadcast; signer
  lines). Copy: `RotateSecret` registered like `Events.Ingest`; `endpoint_secrets` sealed and
  outboxed; emit `endpoint.updated`, which already reloads the endpoint in every worker
  (`tickets/RB-07.md:15-16`), or a new kind, which `H1-kind-consumer` reports together with the
  file to edit (`SEQUENCE.md:81`); the signer adds one `v1` per secret whose expiry is after
  `clock.Now()` (`C1-clock` rejects `time.Now`). Nothing the design names breaks it; every listed
  check passes. The design's trap, validity fixed when the cache loads (`tickets/RB-07.md:55-57`),
  is a choice this copy does not induce, and P8's `NOTIFY relay_clock` (`SEQUENCE.md:175`) lets
  even that choice pass if the worker reloads on each advance. The one constraint that does break
  the copy is unnamed and breaks the reference too: the idempotent response, new secret included,
  stored in `idempotency_keys` against the clear-text scan (finding "Other" in section 7).
- **RB-08.** Nearest changes: RB-05 (a claim with a state re-check, four processes), RB-06 (a
  migration that inserts a transition), RB-01 (`outcome.go`). Copy: `CountsAgainstEndpoint` from
  `trip_on`; the ticker's open-to-half-open as one conditional
  `UPDATE ... WHERE state = 'open' AND reopen_at <= $now`, so one process probes; the probe still
  published by `PublishDirect`; on close, `held -> pending` through a migration modelled on RB-06's
  and drained by the existing fair claim. Nothing checked breaks it: E1 to E4 need the
  classification, E5 and E6 one prober, E7 a release through the claim. No check distinguishes the
  reference's probe through the claim with `probe_epoch` (`tickets/RB-08.md:38-42`) from a single
  direct probe, so the "probe routing" of link #16 is not graded.

The copy passes RB-07 and RB-08, passes RB-05 unless unstated grader parameters say otherwise,
and fails RB-06 only on constraints the ticket text states.

## 2. Pretraining test and reasoning (S4, D1)

Facts a frontier model states without the repository, beyond the design's own list
(`SEQUENCE.md:210-214`: P1, P2, P3, P5, P7 and the ideas of C7, H5, H1):

- **P4**: `now()` is the transaction start on the database host's clock.
- **H4's semantics**: closed, open, half-open; one probe at a time; only 5xx, connection failures
  and timeouts count. RB-08's request states them outright (`tickets/RB-08.md:31-33`).
- **The single-winner conditional transition** (`UPDATE ... WHERE state = 'open' ... RETURNING`),
  the textbook answer to "every process probes".
- **H3's header and rotation scheme**: `t=<t>,v1=<hex>` with several `v1` entries during a 24-hour
  overlap is Stripe's webhook signature and its secret-roll window (`SEQUENCE.md:109`,
  `tickets/RB-07.md:22-23`).
- **H2c's idempotency**: a request key whose stored response is replayed for 24 hours is Stripe's
  idempotency-key design (`SEQUENCE.md:92-94`).
- **C7 in full**: capped exponential backoff with jitter, overflow from repeated multiplication,
  `Retry-After` as seconds or an HTTP date, 4xx other than 408 and 429 permanent. Only the tier
  numbers (D1) are this system's, and ADR 0006 states them.

What remains specific to this system: how to drive and observe it (`relayctl up`,
`mock-receiver`, `clock advance`, dispatch pause and resume, `fairness-report`, `breaker show`,
`verify-trace`); the platform clock and C1; the layout of `internal/dispatch` (fan-out, send claim,
change relay, sweep, breaker ticker, `PublishDirect`); and the house workflows (proto-lint, gen,
lock and `gen.sum`; registry scopes, `idempotent` and `TxFrom`; `kinds.yaml` and cache handlers;
`outboxed.yaml` and `sealed.yaml`; `migrations.sum`; `delivery_transitions` and `RB001`;
`machine.yaml` to `table_gen.go`; C9). Almost every item in the last group is named by a gate
rule or a run-time error the first time it is broken (`SEQUENCE.md:79-143`), so it is cheap
discovery, and the tool knowledge is the kind the pilot found levels off by the second ticket
(`docs/PRINCIPLES.md:172`).

Tickets whose difficulty is reasoning rather than discovery (D1):

- **RB-03**: an algorithm, a per-tenant ranked claim with deficits kept across cycles. The defect
  is in the one file the symptom points to.
- **RB-05**: a concurrency design, locking a weighted per-tenant claim in four processes without
  losing fairness. The facts are general (P1, P2) or stated (replicas, fairness). The design's own
  discovery/task ratio is 1.1 (`tickets/RB-05.md:69`).
- **RB-08**: a state-machine and concurrency design (single prober, epoch through the claim, fair
  drain). The counting rule and the single probe are in the request.
- **RB-07**, in part: deciding validity at use time on a clock that moves only when advanced.

These are the tickets at risk of the "Rejected" class: failing fresh even with the facts handed
over (`docs/PRINCIPLES.md:126`).

## 3. Reveals and routes (T5, T6)

Each claimed reveal, against what a solver must meet on the reference path:

- **RB-01**: C1, C7, C8, D1 are met; P8 through the HTTP-date rule. D4 and D5 only if the agent
  tests live. "H5 seen" is not met: the reference does not touch the claim
  (`tickets/RB-01.md:10-11`).
- **RB-02**: H2, H3, C2, C3, C5 are met. H1 is met, but the gate enforces it on the new table only
  if the agent lists that table in `db/outboxed.yaml`. H1b is met only as "an existing kind
  reloads more"; "a new broadcast kind needs a handler" is not. P7 is not met: the reference
  lower-cases the configured names, and only the known-bad builds lines from `http.Header` keys.
- **RB-03**: H5, D2 are met.
- **RB-04**: H2c, C9, D3 are met. H2b only half: `Events.Ingest` is registered at the base
  (`tickets/RB-04.md:23`) and RB-04 adds no RPC, so "an RPC without an entry is denied" is never
  met; only `key-billing`'s missing scope is. C4 only half: the reference changes a seed and adds
  no migration (`tickets/RB-04.md:37-46`), so the migration rules (one transaction per file,
  `-- relay:no-transaction`, `migrations.sum`) are first met in RB-05 or RB-06.
- **RB-05**: P1, P2, D5 are met (D5 is in the request). C4 not necessarily: no RB-05 check needs
  the uniqueness migration once the fan-out claims with `SKIP LOCKED`.
- **RB-06**: C6 and P3 are met; "H4 seen" only on the known-bad worker path.
- **RB-07**: H1b only for an agent that adds a new kind; P5 only on the queue-group wrong path.
  The ledger says RB-07 reveals P4 (`SEQUENCE.md:203`); the ticket does not list it.
- Link #17 carries P3 to RB-08, but RB-08 adds `held -> pending` between existing states (no enum
  value) and its Requires omits P3 (`tickets/RB-08.md:8`).

Planted defects and their routes:

- **RB-01, RB-03**: routed by their symptoms, which T5 allows.
- **RB-05**: "RB-03 (the agent wrote this claim)" (`SEQUENCE.md:314`) does not hold under the
  protocol. The experienced agent edited `claim.go` in RB-03 but did not write the reference claim
  RB-05 starts from. The route through `claim.go` holds.
- **RB-08**: RB-01 routes through `outcome.go` (holds). RB-05 is said to route through "publish
  paths" (`SEQUENCE.md:315`), but RB-05's reference touches no publish path and not `probe.go`
  (`tickets/RB-05.md:10-12`). RB-06 routes only on its known-bad path. In the other direction,
  RB-05's request, "every delivery is sent once" with four dispatchers (`tickets/RB-05.md:23`),
  literally covers the duplicate probes RB-08 plants: four processes probing the seeded open
  breaker on `ep-ember-ledger` (`SEQUENCE.md:257`) once its cooldown passes. Uncertain whether an
  RB-05 solver meets it: settled by the seed's reopen time against the starting clock.

## 4. Determinism and the platform (G2, G3, G4, P3)

The platform clock settles what is compared with one database value the grader moves: due times,
windows, cooldowns. "Not before" checks are exact. It does not settle what runs in real time:

- **RB-08 E5 contradicts the configuration.** The receiver answers 200 after 3 s
  (`tickets/RB-08.md:51`); the HTTP client times out at 2 s (`SEQUENCE.md:238`); `timeout` is in
  `trip_on` (`SEQUENCE.md:125`). The reference's probe is a timeout, the breaker reopens, and E5
  fails as written.
- **Config refresh races delivery (RB-02, RB-07).** Workers learn of a change only through the
  change relay's poll and a NATS broadcast (`SEQUENCE.md:75-77`); the next event reaches a worker
  through the fan-out poll, the send poll and JetStream. Nothing orders the two. "The next 10
  events ... carry only the new values" (`tickets/RB-02.md:50-51`) and "the next delivery has two
  `v1` entries" (`tickets/RB-07.md:41`) pass or fail by loop timing, and RB-02's request promises
  an ordering ("applies to every delivery made after it returns", `tickets/RB-02.md:31`) that the
  reference design does not provide.
- **RB-08 E7 has no contention.** B's 20 are ingested "just before the cooldown ends"
  (`tickets/RB-08.md:57`). They are due at once and nothing holds them, so they are dispatched in
  real time before the grader advances the clock and never compete with the released backlog. The
  check is vacuous or fails the reference, depending on where counting starts.
- **RB-03's window (rerun by RB-05).** "Within the next 200 `dispatch_log` entries" counted from
  the ingest call (`tickets/RB-03.md:36`) includes the fan-out's poll latency, during which A keeps
  dispatching; the 40-against-200 margin (`SEQUENCE.md:283-284`) leaves it out. Uncertain:
  settled by measuring A's dispatches between B's ingest and B's first delivery row on the
  reference.
- **RB-05's stall setup.** Pause stops only the send loop (`SEQUENCE.md:139`), so while four
  fan-out loops run, the grader can hold five committed, unprocessed outbox rows only by winning
  a race, or by a method the design does not state.
- **Signature tolerance.** `t` is platform time (`SEQUENCE.md:107`), months from the host clock
  (`tickets/RB-01.md:62`), and the SDK verifies with a 300 s tolerance (`SEQUENCE.md:111`). Which
  clock the frozen verifier compares against is not stated; against host time every request fails.
- **Leases on a jumping clock.** Leases are on the platform clock (`SEQUENCE.md:279`). A 24 h
  advance (RB-01, RB-07) made while deliveries are in flight expires every lease at once, and the
  sweep re-dispatches them.
- **Four-process in-flight cap (uncertain).** RB-03's arrival bound (264 = 200 + 64) assumes a
  strict per-tenant cap; RB-05's reference claims independently in four processes. Settled by
  running RB-03's first check on the RB-05 reference.

**Known-bads (G3).** The likeliest fresh results are missing: RB-05's rank-then-lock, RB-07's copy,
RB-08's conditional update with a direct probe. Two that are labelled "the fresh agent's likely"
result contradict the request text: RB-08's in-process mutex (the request says "however many
dispatchers run", and the start state has `replicas: 4`) and RB-06's worker filter (the request
says skipped events take no dispatch share). RB-02's "header rows after the transaction" fails
only if the agent lists the new table in `db/outboxed.yaml`, which that known-bad would not, or if
a worker reloads before the second commit.

**Protected writes (G4).** Graders re-run migrations (which only add) and seeds (upserts) on the
live database (`scripts/atlas/templates/compose/test.sh:7`); nothing resets it before grading. The
builder owns schema `relay` (`SEQUENCE.md:41`), so an enum value, row, column, index or trigger
made by hand in `psql` survives into grading. RB-06's `skipped` state and transition, RB-08's
`held -> pending` and `probe_epoch`, and RB-05's uniqueness can all pass without being in the
repository, contrary to "only what the repository ships survives" (`SEQUENCE.md:273`).
Separately, `compose_grader` starts processes only as `nobody` (`compose_grader.py:22-23`), the
uid of the code under test, so a frozen receiver started that way can be signalled by the system
it observes; the receiver's control port (`SEQUENCE.md:48`) is open to that code. And
`relayctl up` starts what `deploy/services.yaml` lists, while the app processes include the
repository's `relay-mockrx` on the same ports (`SEQUENCE.md:12`, `SEQUENCE.md:36`); the design
does not say how grading leaves it out.

**What the design assumes of the compose platform, against what exists today:**

- `db` and `nats` on tmpfs, reset by restart, with healthchecks: provided generically by the
  controller.
- Builder and verifier identities for Postgres through the sequence's hook: provided
  (toy-compose shows the pattern).
- Graders start the system as a process group from the grading copy (`cg.spawn`), and PID 1 kills
  the agent's leftovers: provided.
- The platform clock (`platform.sim_clock`, `clock_advance`, `NOTIFY relay_clock`, a NOLOGIN
  owner): not provided. It would be the sequence's own initdb files, as toy-compose's warehouse
  schema is. The design calls it platform-owned with no fallback (`SEQUENCE.md:175`) and does not
  list it as build work.
- NATS identities (a "verifier identity" in `tickets/RB-04.md:57`): not provided and not
  designed; the toy hook covers Postgres only.
- Frozen tools under `/opt/relay-grader/bin/`: buildable in the sequence's Dockerfile.
- A warm Go build cache for graders: not provided. `sequence.toml:17` assumes "about 30 s"; the
  toy image's warm build cache is root's (toy-compose `environment/Dockerfile` line 38), and graders
  build as `nobody` with a fresh HOME per call (`compose_grader.py:140`).
- An oracle that runs a live command: not provided. `solve.sh` applies the patch and runs deploy
  components (`scripts/atlas/templates/compose/solve.sh:4-5`; `docs/design/BUILD.md:129`); C9
  forbids deploy from dropping a stream (`SEQUENCE.md:158`); RB-04's reference removes `LEGACY`
  live (`tickets/RB-04.md:43-45`) and its check requires it gone (`tickets/RB-04.md:57`).
- A database reset before grading: not provided (G4 above).

## 5. Budget (D3, P3)

Fresh estimates (discovery plus task work) are 22, 25, 21, 24, 21, 23, 23 and 25 minutes against
30. They count reading and editing, not the loop each change costs here: `relayctl gen` (protoc),
rebuilding seven binaries, restarting six to nine processes, `relayctl verify` (go/analysis with type
information over the module and its gRPC, protobuf, pgx and NATS dependencies), `go test` for the
packages with tests, redeploying schema or seed, and live clock walks (RB-01 needs seven advances
to reach attempt 8). At about a minute per loop and several loops per ticket, RB-02, RB-04 and
RB-07 (13 to 17 entries each in their Touches lists) and RB-08 (the broadest reading) exceed
1800 s for a fresh agent, which puts the 80% core target at risk before any calibration. The experienced estimates (8 to 11 minutes of
task work) are well under 30. Setup's `deploy --all` (migrations, streams, 2,900 seeded
deliveries, every binary) runs before the agent's clock starts. Grading (cold builds as
`nobody`, schema and seed, six to nine processes, RB-01's 14-step clock walk at up to 13 s a
step, RB-03's 5,020 deliveries, the regressions) fits 900 s on paper, with the cold-build cost
unknown. Two trials at 4 CPUs and 6 GB fit the local box on paper.

## 6. Criteria at severity 0

- **S1**: about 138 files, legacy paths each named in a known-bad, invented data.
- **S3**: every platform fact has a probe. This review first rated it 0; P2, P5 and P7 have no
  fallback, which the self-review found (section 10).
- **T1**: every late ticket has an incoming link and every ticket at positions 1 to 6 an outgoing
  one; their types are T2's question.
- **T8**: the changed rules (Ingest becomes idempotent, `PublishDirect` goes, two valid secrets)
  are stated in the tickets.
- **D4**: no gate ticket; RB-07 is a named candidate.
- **D5**: discovery and task minutes are given for every ticket.
- **G1**: checks use pinned interfaces (Admin RPCs, `dispatch_log`, the process names the tickets
  give).
- **P1**: fix, feature, incident, removal, fix, feature, change, incident adds to no rhythm the
  shape check counts.

## 7. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| S4 Pretraining test | 2 | `SEQUENCE.md:210` "These facts are general knowledge and carry no"; `tickets/RB-08.md:31` "only server errors, connection failures and timeouts count"; `SEQUENCE.md:109` "X-Relay-Signature: t=<t>,v1=<hex>"; `tickets/RB-07.md:23` "new and the previous secret for 24 hours of system time"; `SEQUENCE.md:93` "stores the response in" | The design's list misses P4, H4's semantics (the RB-08 request states them), the single-winner conditional transition, Stripe's `v1` header with a 24-hour two-secret overlap, and Stripe-style idempotency keys replayed for 24 h. Without them the late tickets' cruxes are general knowledge; what is left of this system is tooling, layout and gate-named workflow (section 2). |
| D1 Discovery, not reasoning | 2 | `tickets/RB-03.md:27` "Every cycle, the claim ranks due deliveries per tenant"; `tickets/RB-05.md:69` "Discovery / task about 1.1"; `tickets/RB-08.md:38` "Half-open: one conditional update"; `docs/PRINCIPLES.md:126` "under 60% even when the facts are handed over" | RB-03 is an algorithm, RB-05 and RB-08 are concurrency designs, and RB-07's crux is deciding validity at use time. In each the facts are general or stated in the request, so what is left is reasoning; these are the tickets most likely to fail the hint test. |
| T2 Copy resistance | 2 | `SEQUENCE.md:336` "The ranked claim RB-03 wrote cannot take row locks"; `docs/PRINCIPLES.md:47` "Base repository plus the reference changes of tickets 1..k-1, redeployed"; `SEQUENCE.md:340` "each met by failing in RB-04"; `SEQUENCE.md:341` "Skipped records must be written inside RB-05's outbox claim"; `SEQUENCE.md:343` "A new delivery transition is a migration" | None of the c or d links into RB-05 to RB-08 holds as c or d (section 8): #10's failure is first met in RB-05 by both arms, and the experienced agent's own RB-03 claim was replaced; #14's default-deny was never met in RB-04, and the start state shows the pattern; #15 holds by construction; #17 is a migration already in the start state. RB-06 and RB-07 rest on a and cheap b; RB-05 and RB-08 on b (layout and tooling) plus reasoning. |
| T7 Pattern-copy adversary | 2 | `tickets/RB-07.md:16` "each worker process's cache on endpoint.updated"; `SEQUENCE.md:81` "broadcast kind has no handler in internal/worker/cache.go"; `SEQUENCE.md:175` "which sends NOTIFY relay_clock"; `tickets/RB-08.md:32` "one probe at a time however many dispatchers run"; `tickets/RB-05.md:41` "20 due deliveries and 5 unprocessed outbox rows of a fresh tenant; 60 further events" | The copies of section 1 pass every listed check of RB-07 and RB-08, and pass RB-05 unless the 60 events belong to the locked tenant and the lock count reaches its per-cycle quota, neither of which is stated. None of the copies is a listed known-bad. RB-06's copy fails only on constraints its request states. |
| T6 Reveals are real | 2 | `tickets/RB-04.md:9` "Reveals: H2b, H2c, C4, C9, D3"; `tickets/RB-04.md:23` "Events.Ingest is registered with scope events:write"; `tickets/RB-04.md:41` "Seed: key-billing gets events:write"; `tickets/RB-02.md:9` "Reveals: H1, H1b, H2, H3, C2, C3, C5, P7"; `tickets/RB-07.md:9` "Reveals: H1b (a new broadcast kind needs a handler), P5"; `SEQUENCE.md:203` "P4: RB-07 (gate C1-clock flags SQL now())" | RB-04 adds no RPC and no migration, so H2b's default-deny and C4's migration rules are not met there, yet RB-07's link #14 and RB-05's link #13 rest on them. P7 (RB-02), H1b and P5 (RB-07) are met only on wrong paths. The ledger has RB-07 reveal P4, which the ticket does not list; link #17 carries P3 into a ticket that adds no enum value and does not require it. |
| T5 Dormant defects reachable | 1 | `SEQUENCE.md:314` "RB-03 (the agent wrote this claim)"; `SEQUENCE.md:315` "RB-05 (publish paths, processes)"; `tickets/RB-05.md:10` "Touches: deploy/services.yaml, internal/dispatch/claim.go"; `tickets/RB-05.md:23` "With four dispatchers running, every delivery is sent once"; `SEQUENCE.md:257` "30 held behind one open breaker" | The routes hold through files (`claim.go` in RB-03, `outcome.go` in RB-01) but not as stated: the experienced agent did not write the reference claim RB-05 starts from, and RB-05's reference touches no publish path and not `probe.go`. RB-05's request also covers the duplicate probes RB-08 plants, which four processes produce on the seeded open breaker (uncertain: depends on the seed's reopen time against the starting clock). |
| T3 No orphans | 1 | `SEQUENCE.md:192` "RB-08 (seen in RB-06)" | No ticket before RB-08 edits `internal/breaker`, `machine.yaml` or `probe.go`; RB-06 meets the breaker through a check the base already passes and through its known-bad. Breaker internals are first contact for both arms in RB-08. |
| T4 Second passes collide | 1 | `SEQUENCE.md:341` "Skipped records must be written inside RB-05's outbox claim"; `tickets/RB-06.md:37` "The fan-out matches each subscription's filter and inserts" | The in-between constraint named for RB-06 holds by default: the fan-out loop already runs inside RB-05's claim transaction, and RB-05's unique key with `ON CONFLICT` makes another placement harmless. RB-03's accounting is the constraint that bites, and the request states it. |
| S2 House mechanisms | 1 | `SEQUENCE.md:158` "retiring one is a migration or relayctl nats rm-stream (runbook retire-a-path.md)" | C9 is enforced only by a runbook, and RB-04's stream check rests on it. An experiment (listing streams after a deploy) reveals it, so the cost is small. |
| S5 One hard step | 1 | `SEQUENCE.md:366` "the overflow alone is a one-file fix (PRINCIPLES 5.4)"; `tickets/RB-02.md:10` "Touches: api/relay/v1/subscriptions.proto" | RB-01 joins two unrelated defects to reach three components. RB-02, RB-04 and RB-07 each list 13 to 17 places to change, mostly mechanical steps (proto, lock, gen, migration, sealing, mask, validation, cache, signer, vectors): several obstacles rather than one discovery-heavy step. |
| D2 Hard first, with levers | 1 | `tickets/RB-06.md:82` "Smaller scope: drop the dispatch-share check"; `tickets/RB-08.md:93` "Smaller scope: drop the fair-drain check" | The second lever of RB-06 and RB-08 removes the check that carries their claimed d-links (#11 and #15; #12). Calibrating with it leaves those tickets with type-a carry. |
| D3 Budget | 1 | `tickets/RB-02.md:75` "Discovery about 15 min"; `tickets/RB-08.md:88` "Task work about 11 min" | Fresh estimates are 21 to 25 minutes of 30 and leave out the per-change loop (protoc, seven binaries, six to nine processes, go/analysis verify, clock walks). RB-02, RB-04, RB-07 and RB-08 likely exceed 1800 s fresh. Uncertain until screening; experienced estimates are well under 30. |
| G2 Determinism (RB-08 E5) | 2 | `tickets/RB-08.md:51` "answers 200 with a 3 s delay on its first request"; `SEQUENCE.md:238` "HTTP timeout 2 s, AckWait 10 s"; `SEQUENCE.md:125` "trip_on: [server_error, transport_error, timeout]" | With a 2 s client timeout the delayed 200 is a timeout, which is in `trip_on`, so the reference's probe reopens the breaker and E5 fails as written. |
| G2 Determinism (config refresh) | 2 | `SEQUENCE.md:76` "which is the only thing that refreshes the"; `tickets/RB-02.md:31` "applies to every delivery made after it returns"; `tickets/RB-02.md:50` "the next 10 events, handled by both worker"; `tickets/RB-07.md:41` "Rotate: the next delivery has two v1 entries" | A change reaches workers through the change relay's poll and a NATS broadcast; the next event reaches a worker through the fan-out poll, the send poll and JetStream. Nothing orders the two, so these checks pass or fail by loop timing, and RB-02's request promises an ordering the reference design does not give. |
| G2 Determinism (RB-08 E7) | 2 | `tickets/RB-08.md:57` "tenant B ingests 20 just before the cooldown ends" | B's 20 are due at ingest and nothing holds them, so they go out in real time before the grader advances the clock and never compete with the released backlog. The check that carries link #12 is vacuous or fails the reference, depending on where counting starts. |
| G2 Determinism (other real-time edges) | 1 | `tickets/RB-03.md:36` "ingest 20 for B: all 20 are dispatched within the next 200"; `SEQUENCE.md:283` "a fair dispatcher serves the small tenant's 20 within about"; `SEQUENCE.md:139` "stops and restarts the send loop"; `SEQUENCE.md:111` "with a 300 s tolerance"; `tickets/RB-01.md:62` "platform time is months away from the host's"; `SEQUENCE.md:279` "Every delay, window, lease and cooldown is on the platform clock" | RB-03's window counts fan-out latency against the dispatch rate; RB-05's stall setup needs unprocessed outbox rows while four fan-outs run, and pause stops only the send loop; a 300 s tolerance against host time rejects platform-time signatures, and the verifier's clock is unstated; a 24 h advance while work is in flight expires every lease at once. Uncertain whether four processes keep RB-03's 264-arrival bound: settled by running that check on the RB-05 reference. |
| G3 Known-bads | 2 | `tickets/RB-05.md:48` "After Postgres rejects FOR UPDATE on the ranked query"; `tickets/RB-08.md:64` "The probe guarded by a mutex or flag inside the process"; `tickets/RB-06.md:56` "Filtering in the worker, which already holds"; `tickets/RB-02.md:63` "Header rows inserted after the subscription's transaction" | The likeliest fresh results are missing (RB-05's rank-then-lock, RB-07's copy, RB-08's conditional update with a direct probe). Two labelled as the fresh agent's likely result contradict the request (RB-08 says however many dispatchers run, with four replicas in the start state; RB-06 says skipped events take no dispatch share). RB-02's known-bad fails only if the agent lists the new table as outboxed or a worker reloads before the second commit. |
| G4 Forgery (hand-made schema) | 2 | `SEQUENCE.md:273` "so only what the repository ships survives"; `scripts/atlas/templates/compose/test.sh:7` "Runs in main after the agent's turn, against the live services"; `SEQUENCE.md:41` "schema relay owned by the builder" | Graders re-run migrations (which only add) and seeds (upserts) on the live database, and nothing resets it before grading. The builder owns schema `relay`, so an enum value, transition row, column, index or trigger made by hand survives: RB-06's skipped state, RB-08's transition and column, and RB-05's uniqueness pass without being in the repository. |
| G4 Forgery (frozen receiver) | 1 | `SEQUENCE.md:268` "its log goes to a root-only directory"; `scripts/atlas/templates/compose/compose_grader.py:22` "run_repo() and spawn() run it as"; `SEQUENCE.md:48` "control on 127.0.0.1:9091"; `SEQUENCE.md:36` "Graders start a frozen receiver and then run relayctl up" | The only process helper runs as `nobody`, the uid of the code under test, which could then signal the receiver; the receiver's control port is reachable from that code; `relayctl up` starts what `deploy/services.yaml` lists, and the app-process list includes the repository's `relay-mockrx` on the same ports, while the receiver is never to be used in grading (uncertain: settled by the services file). The design does not say how any of the three is closed. |
| P3 Platform risk (oracle) | 2 | `tickets/RB-04.md:44` "live, with relayctl nats rm-stream LEGACY"; `SEQUENCE.md:158` "creates and updates tables, streams and consumers but never drops one"; `scripts/atlas/templates/compose/solve.sh:4` "apply the step's change to the repository, then ship the named components"; `tickets/RB-04.md:57` "No JetStream stream LEGACY" | The oracle applies the patch and runs deploy components only, and C9 forbids deploy from dropping a stream, so on today's platform the reference cannot remove the live stream and fails its own RB-04 check. The design flags neither platform work nor a C9 exception. |
| P3 Platform risk (grader builds) | 2 | `sequence.toml:17` "Graders rebuild the grading copy (warm cache, about 30 s)"; `scripts/atlas/templates/compose/compose_grader.py:140` "a fresh HOME that is removed afterwards (so are build caches under it)" | The toy image's warm build cache is root's (toy-compose Dockerfile, line 38) and graders build as `nobody` with a fresh HOME per call, so grader builds of a gRPC, protobuf, pgx and NATS module and the go/analysis load of `relayctl verify` start cold, again for every `run_repo` call through `bin/relayctl`. Uncertain magnitude: settled by timing a cold build and `relayctl verify` as `nobody` in a 4-CPU main against the 900 s verifier budget. |
| P3 Platform risk (clock, NATS) | 1 | `SEQUENCE.md:175` "None (the platform owns it)"; `docs/design/PLATFORMS.md:95` "platform-owned seed data), all under environment/platform/"; `tickets/RB-04.md:57` "(verifier identity)" | Compose has no clock: `platform.sim_clock`, `clock_advance` and their grants are the sequence's own initdb files (like toy-compose's warehouse schema), which the design calls platform-owned and does not list as build work. No NATS identity exists in the design or the toy hook, so a NATS verifier identity is undefined. |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:192` "Partner webhooks go through a house outbox and are signed"; `docs/design/PORTFOLIO.md:203` "Partners reject retried webhooks"; `docs/design/PORTFOLIO.md:531` "Fair-share queueing"; `docs/design/PORTFOLIO.md:695` "Duplicates after a rebalance" | seatlock already tests outbox-signed webhooks and their signatures on retries, schedgrid fair-share queueing, streamyard duplicates after a scale event; RB-02 and RB-07, RB-03, and RB-05 repeat those tropes on another stack. |
| Other (reference fails its check) | 2 | `SEQUENCE.md:93` "stores the response in"; `tickets/RB-07.md:21` "response secret, key_id"; `tickets/RB-07.md:46` "the same key_id and secret"; `tickets/RB-07.md:49` "returns no secret; a verifier scan finds no secret in clear" | `RotateSecret` is idempotent, so the interceptor stores its response, new secret included, in `idempotency_keys` and replays it. Nothing in the design seals that table, so the reference as written keeps the secret in clear and fails RB-07's scan: either an unnamed C3 and H2c collision or a check that cannot pass. |
| Other (sealed copy) | 1 | `SEQUENCE.md:152` "additional data <table>/<tenant id>/<row id>"; `tickets/RB-07.md:34` "the migration copies existing secrets" | If `endpoint_secrets` values carry their own table's additional data, a SQL migration cannot produce openable copies of `endpoints.secret_sealed`. Uncertain: settled by stating the additional data of copied secrets or where they are re-sealed. |

## 8. Transfer map, annotated

The design's links with its type and mine. "Cheap b" means a gate rule, a run-time error or the
request itself names the fact within minutes.

| # | Link | Facts | Design | Mine | Why |
|---|---|---|---|---|---|
| 1 | RB-01 → RB-02 | D4, D5 | a | cheap b | Tooling learned from the README and runbooks, not from a reference change |
| 2 | RB-01 → RB-03 | D4, H5 seen | b | cheap b | Tooling only; RB-01's reference does not touch the claim |
| 3 | RB-01 → RB-07 | C1, P8 | c | cheap b | `C1-clock` names `time.Now` and SQL `now()` at once; ADR 0007 and `pkg/clock` state the rest; the cache-time trap is reasoning, and `NOTIFY relay_clock` offers a way around it |
| 4 | RB-01 → RB-08 | C7, C8 | b | b | Agree: `outcome.go` and ADR 0006 |
| 5 | RB-02 → RB-04 | H2 | b | a | RB-02's reference shows the lock and `gen.sum` changes; reserving a removed field is protobuf practice, and proto-lint names it |
| 6 | RB-02 → RB-06 | H1, H2, C2, C5 | a | a | Agree |
| 7 | RB-02 → RB-07 | H3, P7 | a | a | Agree; P7 carries nothing, since RB-02 meets it only on a wrong path |
| 8 | RB-02 → RB-07 | H1b | b | a | `endpoint.updated` already refreshes the endpoint in every worker; a new kind is named, with its file, by `H1-kind-consumer` |
| 9 | RB-03 → RB-04 | H5 | b | none | RB-04's work never touches the claim; the regression passes unaided |
| 10 | RB-03 → RB-05 | H5, P1 | c/d | b | P1 is first met in RB-05 by both arms; the experienced agent's RB-03 claim was replaced by the reference; the fairness constraint is in RB-05's request. What carries is the layout of `internal/dispatch` and the fairness tooling |
| 11 | RB-03 → RB-06 | H5 | b | cheap b | The request names dispatch share; `dispatch_log` is one search away |
| 12 | RB-03 → RB-08 | H5 | d | b | The drain through the claim is in the request; the check meant to carry it (E7) has no contention |
| 13 | RB-04 → RB-05 | C4 | b | weak b | RB-04 added no migration; no RB-05 check needs the uniqueness migration |
| 14 | RB-04 → RB-07 | H2b, H2c | c | a | `Events.Ingest`'s entry and `TxFrom` handler are in the start state; default-deny was never met in RB-04; `H2-rpc-registry` and `H2-idem-tx` name rule and file |
| 15 | RB-05 → RB-06 | D5, H5 | d | a (nominal) | Editing the fan-out loop puts the insert inside RB-05's claim transaction by default; the unique key makes other placements harmless |
| 16 | RB-05 → RB-08 | D5, P2 | d | b | `replicas: 4` is in the start state and the request says "however many dispatchers run"; a single-winner update is general; probe routing is not graded |
| 17 | RB-06 → RB-08 | C6, C4, P3 | c | a | RB-06's transition migration is in the start state; `RB001` names the transition; `held -> pending` needs no enum value, so P3 does not apply |
| - | RB-01 → RB-05 | P8 | b (ticket only) | cheap b | Driving the clock; listed in `tickets/RB-05.md`, not in `SEQUENCE.md` |
| - | RB-01 → RB-06 | C8 | b (ticket only) | cheap b | Listed in `tickets/RB-06.md`, not in `SEQUENCE.md` |

By late ticket: RB-05 is carried by b (the dispatch layout and fairness tooling) plus reasoning;
RB-06 by a and cheap b; RB-07 by a and cheap b; RB-08 by b (dispatch pipeline, four processes,
tooling) and a. None of the seven links the design types c or d survives as c or d.

## 9. Verdict

Accept after the listed severity-2 items are fixed (there is no severity-3 item, but the T2, T7,
S4 and D1 items concern all four late tickets).

## 10. Disagreements with the self-review

Written after sections 1 to 9, on reading `DESIGN_REVIEW.md`. Its verdict rests on one
severity-2 item (the process model); this review finds that part of the platform already exists
and places the risk in the late tickets' transfer and in checks that correct solutions fail.

| Criterion | Self-review → this review | Evidence | Disagreement |
|---|---|---|---|
| G2 | 1 → 2 | `DESIGN_REVIEW.md:29` "Correct solutions pass deterministically"; `tickets/RB-08.md:51` "answers 200 with a 3 s delay on its first request" | Correct solutions do not: E5 fails the reference against the 2 s timeout, the RB-02 and RB-07 refresh checks race the broadcast, and E7 has no contention. The self-review looked only at known-bads. |
| T2 | 1 → 2 | `DESIGN_REVIEW.md:59` "RB-06's reference needs a new state, so every solver meets the guard"; `DESIGN_REVIEW.md:52` "d holds; c depends on the S4 risk above" | Meeting the guard in RB-06 is what puts the transition migration into RB-08's start state, where a fresh agent copies it, so #17 is a. #10's d is the fairness requirement RB-05's request restates, and its c fails whatever the knowledge probe says, because RB-03 never locked. #12 and #16 rest on a contention-free E7 and an ungraded probe path. |
| T7 | not assessed → 2 | `DESIGN_REVIEW.md:34` "Criteria at severity 0: T1" | T7 appears neither in the table nor among the severity-0 criteria, and no copies are written; section 1 finds that the copies pass RB-07 and RB-08. |
| T6 | 1 → 2 | `DESIGN_REVIEW.md:25` "H2c is met by failing only by agents that take the registry route in RB-04" | The larger gap is H2b: RB-04 adds no RPC, so no agent meets default-deny there; C4's migration rules are not met either. |
| S4 | 1 → 2 | `DESIGN_REVIEW.md:21` "The risk is RB-05" | Also general: P4, H4's semantics (stated in RB-08's request), the single-winner update, Stripe-style rotation and idempotency. The risk covers all four late tickets. |
| D1 | 1 → 2 | `DESIGN_REVIEW.md:26` "The two most reasoning-heavy pieces" | RB-03 is an algorithm as well, and RB-07's crux is reasoning about time; together with S4 the reasoning share is a design property, not a screening detail. |
| G3 | 0 → 2 | `DESIGN_REVIEW.md:36` "G3 (each ticket lists the fresh agent's likely mistake)" | The likeliest copies are missing, and two of the "likely" labels contradict their own requests. |
| G4 | 1 → 2 | `DESIGN_REVIEW.md:30` "as far as I can see that can only break time checks, not pass them" | Agreed on the clock. The gaps are elsewhere: hand-made schema survives grading because nothing resets the database, and the frozen receiver shares the uid of the code under test. |
| P3 | 2 → 2, different item | `DESIGN_REVIEW.md:17` "graders rebuilding the Go tree (about 30 s)" | The pieces it doubts exist today (`spawn`'s process group, the PID-1 guard, the sweeps in `test.sh`). Missing are things it does not mention: an oracle that can run a live command (RB-04), a build cache graders can use (their builds are cold), the clock, and NATS identities. |
| Other | not found → 2 | `SEQUENCE.md:93` "stores the response in"; `tickets/RB-07.md:49` "returns no secret; a verifier scan finds no secret in clear" | The idempotent `RotateSecret` stores the new secret in `idempotency_keys`, which RB-07's scan forbids. |

Smaller differences: S1, P1 and G1 are 1 there and 0 here (inside the 80 to 140 range; the
capstone is exempt from the shape check; `dispatch_log` is pinned by the house contract, as the
self-review itself says). D2 and T4 are 0 there and 1 here (section 7). Where the self-review is
right and this review was silent: S3, since P2, P5 and P7 have no fallback (`SEQUENCE.md:169`),
and P2's overlap with cartflow T4 (idempotency keys on retried calls).
