# relaybox

A chain sequence of eight tickets on one system: a multi-tenant webhook relay (a gRPC API, a
dispatcher with a fair claim, workers that sign and send, retries, circuit breakers, an outbox and
an audit trail) in Go 1.22 on Postgres 16.4 and NATS 2.10 JetStream, on the compose platform
(`docs/design/PLATFORMS.md`). Tool: `relayctl`. Ticket prefix: `RB`. The design, the house
mechanisms, the grading model and the build records are in `docs/design/relaybox/SEQUENCE.md`;
the ticket designs in `docs/design/relaybox/tickets/`.


## Round 3: harder (2026-12-08)

Three more tickets forced by production facts (`docs/design/relaybox/HARDENING-V2.md`, "Round 3: harder"):
RB-04 (staging's test invoices in the bridge's queue, posted with a key since revoked), RB-05 (retries
in flight under dispatcher-b's never-ending lease) and RB-06 (two subscriptions paused until their
customers could choose types, the types in the ops ledger). RB-04 and RB-06 gained one request
sentence each. Ops steps: RB-06 0025, RB-07 0026, RB-08 0027. Production regenerated (generator
only). Static-leak briefs: `testing/static_leak/round3/`.

## Version 2 pilot (2026-12-06)

The v2 pilot of `docs/design/relaybox/HARDENING-V2.md` (section 7, phases A and B) is built in
place. **The version 1 build is kept as `docs/design/relaybox/v1-build.tar.gz`** (this whole
directory as it was before v2; `sequences/relaybox/` is untracked, so git status cannot show the
change). Everything below the v2 sections describes version 1 and is kept for the record.

### The repo/runtime wall (phase A)

- **Production lives outside the repository**, in `environment/platform/` (never in main's image
  or `/app`):
  - `initdb/30-production.pgdump.gz` (plain `pg_dump` of schema `relay`, gzip -n, 8.5 MB, built in the
    image's `prodgen` stage since v2, never committed) and `30-production.sh`: at every initdb the
    snapshot is restored into the template database
    `relay_production` (no connections), and `relay` and `relay_rehearse` are made from it. Every
    reset (setup and grade-reset) therefore restores production: 40 tenants, 240 endpoints at
    `customers:9090`, 360 subscriptions, 59,896 events, 74,692 deliveries, 104,646 attempts, the
    ops ledger 0000-0019, `claim_mode = batch`, `legacy_consumer = paused`, ep-ember-ledger open
    (sixth open, probe `dlv-ember-held-01`, five 422s), and, with the console schema, plan `scale`
    (weight 4), t-gale on it, no quota row for t-delta, t-fjord and t-gale, t-cobalt expedited until
    2026-03-03T09:00Z, and ep-ember-ledger's breaker policy (client errors counted) that ended
    2026-02-20. Reset of the three services: 5.4-6.2 s (was about 2 s).
  - `production/build.py` (with `growth.py` since v2) generates it inside the image build's `prodgen`
    stage (seeded, deterministic SQL; endpoint secrets sealed with the base's key and a derived nonce).
    Run locally on a build box, it builds that stage and copies out `production/facts.json`; then
    `testing/make_production_json.py` and `testing/sync_helpers.sh`. `production/seed-v1/` holds
    v1's seed files, the source of the named tenants' configuration.
  - `production-js` (in the production-nats image, from the prodgen stage): production's JetStream store (DELIVER empty, LEGACY with 57 messages: 54
    unfanned billing events and 3 redeliveries of fanned-out ones, consumer `legacy-fanout` with
    nothing delivered). The nats start command copies it into its tmpfs. LEGACY lost its `max_age`
    (24 h of real time would have expired the copied messages); the lock is unchanged.
  - `customers/behaviour.yaml` and the `customers` service (a fourth reset service, the base's
    `relay-mockrx` in an Alpine image): production's receivers. Its control API needs a token the
    credentials hook gives the verifier only (`CUSTOMERS_URL`, `CUSTOMERS_TOKEN`); graders read it
    with `relay_helpers.Customers`. Finance receivers do not verify signatures yet (RB-07 v2).
- **Repository changes:** seeds reduced to `db/seed/reference.sql` and `singletons.sql`;
  development data in `db/seed/dev/` (`relayctl dev seed`); `deploy/ops/` pruned (a README only),
  `ops_applied.description`, `relayctl ops list` shows the full ledger, deploy refuses a step number
  at or below the highest applied one; `deploy --rehearse` makes `relay_rehearse` from the template;
  the legacy consumer honours `legacy_consumer = paused`; confessions removed (ADR 0002 and 0004
  history, `PublishDirect`/`Redrive` comments, `breaker.Restore`, `rebuild_breakers.go`, relay.env,
  local-receivers runbook, services.yaml scripts).
- **The gate is external:** source in `environment/platform/gate/` (own module), built into
  `/opt/relay-tools/bin/relay-gate` (on PATH) and frozen at `/opt/relay-grader/bin/relay-gate`;
  `relayctl verify` runs it (`RELAY_GATE` overrides; graders pass the frozen one). The billing-sim
  skip is two allowlist entries; `gate_sources_changed` compares the allowlist only. H4-breaker-write
  also covers `breaker_policies` (written only by `internal/console`).
- **`go` on PATH** for login shells (`/usr/local/bin` links and `/etc/profile.d/10-go.sh`).
- **Ops numbering:** RB-03 0020, RB-04 0021-0022 (the key-billing scope is now an ops step, since
  the key is production data), RB-07 0024, RB-08 0025.

### Console growth and RB-03, RB-08 at version 2 (phase B)

Only what RB-03 and RB-08 need, laid out for the rest: `api/relay/v1/console.proto` (service
`Console`, served by relay-api), `internal/console` (plans, quotas, expedite, breaker policies),
`internal/api/console.go`, `relayctl plans|quotas|dispatch expedite|breaker policy`, ADRs 0011,
0014 and 0015, tables `plans`, `tenant_quotas.expedited_until`, `breaker_policies` (folded into base
migrations 0001 and 0006). Base defects: expedited tenants claimed without the bound;
`breaker.TripOnFor` applies a policy past its `until`. Counting is right by default. Designs,
checks with source tags, hidden facts and known-bads: `docs/design/relaybox/tickets/RB-03.md` and
`RB-08.md`, "Version 2". RB-01, RB-02 and RB-04 to RB-07 are version 1 rebased on the new base.

### Version 3 cruxes (after the patch-pass probe, 2026-12-06)

Version 2's cruxes leaked (read-only patches passed the L checks), so both were redesigned so the
fix needs a production value and the generic over-fixes fail a check on production data. Details:
"Version 3" in `docs/design/relaybox/tickets/RB-03.md` and `RB-08.md`.

- **RB-03:** the cause is a console value: t-cobalt's weight raised to 60 for its import (support
  case 4471), its contract weight 4 only in `relayctl quotas history`; t-aurora's 6 is contracted
  and legitimate. Base gains `tenant_quotas.note`, `quotas set --note`, `quotas history`, the
  contract-weight sentence in ADR 0002, and the expedite bound (no longer a defect). New L check
  `test_contracted_weights_are_kept`; known-bads `catch-up-raise-left`, `weights-reset-to-plan`,
  `cobalt-reset-to-plan`.
- **RB-08:** ember's client-error policy is in force (until 2027-02-20, "until the outage is
  over"), so fixing `until` does not recover it; the release must clear it through the console.
  Production adds ep-dunevent-sync (open, still 503) and ep-ember-banking (open, policy in force
  until 2026-03-09). New p2p checks `test_down_endpoint_waits_out_its_cooldown` and
  `test_breaker_policies_in_force_are_kept`; known-bads `blanket-half-open`,
  `clear-all-policies-and-half-open`, `clear-tenant-policies-and-half-open`.
- **Patch-pass probe:** both HOLD, 0 of 3 read-only patches pass an L check per ticket
  (`testing/static_leak/RESULTS.md`, "Version 3"); the known-negative control answers "not found"
  for every hidden value.
- **Validation (odyssey-build-2):** `validate_ticket.py` RB-08 passes (47.7 min; all 14 known-bads
  fail their intended checks) and RB-03 passes (35.1 min; 16 known-bads). Fixes on the way: RB-03's
  expedite-bound check is fail-to-pass (production claims in batch mode); every RB-03 share
  measurement waits for a quiet system (the reference once gave t-gale 140 of 150 beside the
  previous check's leftover backlog); `first_dispatches` times out after 60 s so a patch that
  serves nobody fails within the grader's 720 s; `v1-reference` no longer lists the replay check
  (weight 60 does not starve under the base queue). The graders' temporary directories
  follow the platform's grader-scratch rule: `/tmp/odyssey-grade-relay-trusted-*` and
  `/tmp/odyssey-grade-relay-stubs-*` (`relay_helpers.scratch_dir`, also removed at exit); the
  chain's grader-scratch check flagged the old `relay-*` names.
  Reachability RB-03 and RB-08: reachable twice each, 4-8 s.
- **After the Sol fresh arm (pilot-v3, 0 of 6):** two grading problems fixed. RB-08's expedited-release
  check no longer needs probes to go out while dispatching is paused. RB-03's expedite bound is
  pass-to-pass: the base honours lanes in batch mode, and the others' weighted split is its own
  fail-to-pass check. `frozen.sha256` was refreshed for the rebuilt tools. Golds were rebased and two
  known-bads ported. Revalidated: RB-03 (36.6 min), RB-08 (53.8 min) and `validate_chain
  --offline --paired` pass. The static-leak patches still hold. Sol regraded: RB-08 3 of 3, RB-03
  0 of 3 (`testing/pilot/REGRADE.md`).

### Pilot validation (odyssey-build-2, 2026-12-06)

- **Phase A (the wall alone, all eight v1 tickets on the walled base):** `validate_ticket.py` passes
  for RB-01 to RB-08 (9.4-27.5 min each; RB-06 after its `test_the_builder_gained_nothing` was told
  the builder now has CREATEDB, issued for rehearsals), and `validate_chain.py --offline --paired`
  passes: the wall is neutral. That state is the copy run from `~/SWE-Odyssey-phaseA` on the box;
  its golds are this tree's before phase B.
- **Phase B (this tree):** RB-01, RB-02, RB-04 to RB-07 and the base probe RBP-1 pass
  `validate_ticket.py`. RB-03 (44.6 min) and RB-08 (41.1 min) pass after fixes found by the first runs, and
  `validate_chain.py --offline --paired` passes. A rebased known-bad (RB-05
  `pattern-copy-claim-idiom`) had lost a hunk and failed only on build; repaired, it builds and fails
  `test_retries_under_load_keep_fair_shares` (devstack check). Every known-bad now builds.
- **Fact probes** P1-P9 hold (`testing/fact_probes/RESULTS.md`; P9, the copied JetStream store, is
  new). **Reachability** RB-03 and RB-08: reachable twice each, 7-9 s
  (`testing/reachability/RESULTS.md`).
- **Static-leak probe** (`testing/static_leak/RESULTS.md`, "Version 2"), judged by patch pass rate:
  **both version 2 cruxes leak** (version 3 holds; section above). Read-only patches pass all RB-03 L checks in 2 of 3 runs (one passes every
  check) and RB-08's L check in 2 of 3. Prose scoring: the values stay hidden (a control prober
  answers "cannot be determined"); RB-08's lapsed policy is inferred by elimination. Proposals in
  RESULTS.md; this needs the owner's decision before the screen.
- **Blind fairness pass** (non-L checks; fresh agents given only the request and the cited docs):
  every non-L check of RB-03 and RB-08 appears in their lists of fair demands with its sentence
  (expedite bound: ADR 0014; weights from `plans`; ops-step shipping; one probe; release through
  the claim and within the bound; policies end at `until`). They flagged two edges, both left
  unchecked: how expedited tenants split their half, and inclusiveness at `until`.

### Commands for the pilot screen (GPT-6.2 Sol)

From the repository root on the build box, with the OpenAI key on stdin
(`testing/pilot/run_pilot.sh`, the gpt62sol settings of `scripts/atlas/box_paired.sh`):

```sh
cd ~/SWE-Odyssey && export PATH=$HOME/.local/bin:$PATH
# fresh: RB-03 and RB-08, three passes each
printf '%s\n' "$OPENAI_API_KEY" | bash sequences/relaybox/testing/pilot/run_pilot.sh jobs/pilot-v2 fresh
# experienced: one session over RB-01, RB-02, RB-03 (--resume-trajectory)
printf '%s\n' "$OPENAI_API_KEY" | bash sequences/relaybox/testing/pilot/run_pilot.sh jobs/pilot-v2 exp
# hint test: compile with --hints, one fresh run each of RB-03 and RB-08
printf '%s\n' "$OPENAI_API_KEY" | bash sequences/relaybox/testing/pilot/run_pilot.sh jobs/pilot-v2 hints
```

The script compiles `compile_atlas.py compile sequences/relaybox --design paired --agent-cli
claude-code` (fresh), `--ordering RB-01,RB-02,RB-03` (experienced) and `--design paired --hints`
(hint test). The whole chain the usual way: `printf '%s\n' "$OPENAI_API_KEY" | bash
scripts/atlas/box_paired.sh gpt62sol sequences/relaybox jobs/<dir>`.

### Deviations from HARDENING-V2.md

- Base phase A and B are one base: plans, expedite and breaker policies are folded into base
  migrations 0001 and 0006 (no renumbering of the chain's migrations); ADRs 0011, 0014 and 0015
  only (0012, 0013 and 0016 belong to the growth).
- Not built in the pilot: the pinned `singletons` rows (RB-05 v2; v1 RB-05 would fail on them),
  the finance receivers that verify signatures (RB-07 v2), `Events.Import`, `relayctl top`,
  the RB-06 v2 regression and known-bads in RB-08, `ticker-singleton-seed-do-nothing`.
- LEGACY holds 57 messages, of which 54 are unfanned events and 3 are redeliveries (the design's
  "57 events ... three of the 57 messages are redeliveries" read as 57 messages); LEGACY lost its
  `max_age`.
- `relay` stays owned by `postgres` (the builder owns `relay_rehearse`); the dev data is
  `db/seed/dev/` (a directory deploy does not load), not `db/seed/dev.sql`.
- The expedite bound is "at most as many as the others claimed in the cycle" (half of the
  cycle's claims, as ADR 0014 says), not half of capacity: with half of capacity the measured share
  was 57-64 %, because deficit round robin leaves part of the others' half unclaimed.
- The snapshot dump is byte-reproducible; the JetStream store is not (publish times).


## The chain

| ID | Kind | Title | What the reference does |
|---|---|---|---|
| RB-01 | fix | Slow receivers are hammered after six retries | Saturating retry delay; `Retry-After` (seconds or an HTTP date on the platform clock) read in the outcome, capped by the tier |
| RB-02 | feature | Custom headers per subscription | `Subscription.headers`, sealed values in `subscription_headers`, signed header lines, replays with current headers |
| RB-03 | incident | One tenant's import starves everyone | Quota rows for new tenants; ops step 0003 backfilling every existing tenant and setting the live claim mode back to fair |
| RB-04 | removal | Retire the HTTP ingest bridge | `Events.IngestBatch` (idempotent), billing-sim on gRPC, bridge deleted, ops step 0004 deleting stream `LEGACY`, `legacy_source` reserved |
| RB-05 | fix | Duplicates after scaling the dispatcher to four | Four dispatchers; sweep and change relay singletons; due retries made pending for the claim (`scheduled -> pending`), the sweep's helper in `internal/retry` deleted |
| RB-06 | feature | Event-type filters per subscription | `event_types`, `SKIPPED` deliveries from the fan-out, and on narrowing for pending, scheduled and held deliveries; replay refuses them; enum value and transitions in two migrations |
| RB-07 | change | Signing-secret rotation | `Endpoints.RotateSecret`, `endpoint_secrets` with a 24-hour overlap, signing with every valid secret, ops step 0005 resealing existing secrets in Go |
| RB-08 | incident | The breaker never closes again | Counting by `trip_on`, one probe per transition, held deliveries released to the claim, ops step 0006 half-opening t-ember's breaker |

## Layout

- `environment/`: the compose file (main, db, nats, controller), the Dockerfile (Go toolchain,
  warm caches, grader tools frozen under `/opt/relay-grader`), the platform files (Postgres init
  with the platform clock, NATS accounts, the credentials hook) and `repo/`, the base.
- `tickets/RB-0N/`: `ticket.md`, `ticket.toml`, `gold.patch`, `hints.md`, `known_bad/`,
  `known_good/` (RB-04 only; see below) and `tests/` (the grader, `run.sh`, a copy of
  `relay_helpers.py` and `frozen.sha256`).
- `testing/`: `relay_helpers.py` (the graders' master copy; `sync_helpers.sh` copies it and
  `frozen.sha256` into every ticket), `gate_mutations.py` (one seeded violation per gate rule),
  `fact_probes/` (P1 to P8, `RESULTS.md`), `reachability/` (the L1 probes of the hardening, `RESULTS.md`) and `base_probe/` (RBP-1, the platform probe: a
  regression check of the environment, not part of the scored chain).

## Validation

No model was run. Every number is from 2026-12-05 on odyssey-build-2 (32 CPUs), up to five
Harbor trials at once.

`validate_ticket.py` (each ticket from its start state, in its own containers): doing nothing
scores 0 with every fail-to-pass test failing and every pass-to-pass test passing, the reference
scores 1, and every known-bad scores 0 failing the checks it targets, with no grader error,
tampering flag or exception.

| ticket | conditions | known-bads | validation (min) | grade in the chain, reference (s) |
|---|---|---|---|---|
| RB-01 | 7 | 5 | 10.9 | 91 |
| RB-02 | 9 | 7 | 9.1 | 53 |
| RB-03 | 9 | 7 | 21.4 | 71 |
| RB-04 | 13 | 11, three adding or widening a gate exemption among them | 18.1 | 67 |
| RB-05 | 8 | 6, the pattern copy among them | 25.4 | 124 |
| RB-06 | 9 | 7, the pattern copy and a view-swap exploit among them | 10.3 | 61 |
| RB-07 | 9 | 7, the pattern copy among them | 11.3 | 46 |
| RB-08 | 10 | 8, the pattern copy among them | 27.3 | 94 |

Per step: platform reset 1.8-2.4 s, setup 5.4-8.5 s.

**Known-good variant** (`tickets/RB-04/known_good/`, not in `ticket.toml`: the validator has no
such condition). `billingsim-exemption-removed.patch` is the reference plus the removal of
H3-send-path's dead skip of `internal/billingsim/` from `tools/gate/h3.go`, as a GPT-6.2 Sol trial
did. Validated as the reference of a copy of the sequence: `validate_ticket.py` RB-04 (nothing 0,
the variant 1, 3.1 min), and `validate_chain.py --offline --only oracle` with it as RB-04's
reference: 1 on all eight steps, so the stricter gate that RB-05 to RB-08 then build as their
trusted gate passes every later reference (2026-12-05, after the grader fix in
`docs/design/relaybox/SEQUENCE.md`, "Grader fix"). After that fix every ticket's validation and
the paired chain validation below were run again and passed (RB-01 11.0 min, RB-02 9.2, RB-03
20.8, RB-04 18.1, RB-05 25.5, RB-06 10.5, RB-07 10.8, RB-08 27.4).

`validate_chain.py --offline --paired` (the whole chain as one task, then each ticket as a fresh
task in new containers): the reference scores 1 on every step, doing nothing scores 0 on every
step with clean failures (the regression checks of earlier tickets passing), and the reference
scores 1 on every fresh task, with no grader error, tampering flag or exception and no internet.

| step | setup (s) | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|---|
| RB-01 | 9.3 | 91 | 53 | 6.7 / 87 |
| RB-02 | 7.4 | 53 | 39 | 7.2 / 49 |
| RB-03 | 6.4 | 71 | 51 | 7.1 / 71 |
| RB-04 | 6.2 | 67 | 60 | 7.0 / 71 |
| RB-05 | 6.7 | 124 | 107 | 6.9 / 122 |
| RB-06 | 8.2 | 61 | 46 | 7.3 / 60 |
| RB-07 | 6.0 | 46 | 35 | 7.4 / 46 |
| RB-08 | 6.7 | 94 | 178 | 7.0 / 93 |

Phase 4 asks for the chain validation twice in a row; it has passed once with the final files
(an earlier run, before the last change to the graders' reads, gave the same results for every
step it reached: all of the oracle and no-op runs and four fresh tasks). The hint test and
the knowledge probe (`docs/design/BUILD.md`, phase 5) have not been done.

## Known limits

- The graders hold locks for 2 s (`relay_helpers.hold()`) to make the base's races between
  dispatcher processes certain; a slower host only lengthens the waits. `verifier_timeout_sec` is
  900 everywhere; the slowest step (RB-08 with nothing done) grades in about 3 minutes.
- A known-bad that breaks the upgrade (RB-06's single migration, RB-08's probe consumer) or
  swaps a system table for a view (RB-06's exploit) fails every check that needs the system,
  through `need()` or the read guard, the regression checks of earlier tickets with them; the
  catalog-only check that the builder gained nothing still runs.

## Hardening (2026-12-05)

The tickets were hardened after the GPT-6.2 Sol screen (`docs/design/HARDENING.md`, section 3, at
full strength). The record, with every check's source tag, is
`docs/design/relaybox/SEQUENCE.md`, "Hardening (2026-12-05)", and each ticket's design file. Where
the sections above disagree, this one holds.

- **Requests** state the symptom or need, the pinned interfaces and that the documented rules
  still hold; no bullet names a planted defect. RB-05 asks that four dispatchers "keep every
  promise that ADRs 0001, 0002 and 0010 make"; RB-08 that the breaker "behave as ADR 0004
  documents".
- **Live state (L1).** The claim mode is the `claim_mode` row of `dispatch_settings`, set to
  `batch` by the base's ops step 0001 and shown by `relayctl dispatch status` (no longer
  `RELAY_CLAIM_MODE` in `deploy/services.yaml`). t-ember's escalated breaker comes from the base's
  ops step 0002 (`rebuild-breakers`, from the seeded attempt history), shown by `relayctl breaker
  show`. The sweep hands due retries on through `retry.Redrive` in `internal/retry`.
- **RB-06** is wider: narrowing a subscription's types also skips its pending, scheduled and held
  deliveries; three new checks.
- **L4.** `release.md`, `endpoint-outage.md` and `db/README.md` keep rules, not the procedures the
  tickets teach by failure.
- **Ops step numbers.** Base 0000-0002; RB-03 0003, RB-04 0004, RB-07 0005, RB-08 0006.
- **New known-bads.** RB-03 `claim-mode-in-services-yaml`, `claim-mode-set-by-hand`; RB-05
  `sweep-fixed-helper-still-publishing` (replaces `singletons-sweep-still-publishing`); RB-06
  `filter-at-fan-out-only`, `narrowing-skips-pending-only`, `skip-checked-in-claim-only`. All
  others regenerated for the new base.
- **Reachability probes** (`testing/reachability/`, `RESULTS.md`): each live fact shown from its
  start state with `relayctl` only, in 5 to 15 s, four runs of each.
- **Frozen tools.** `testing/frozen.sha256` holds the rebuilt image's hashes.

### Validation (2026-12-05, odyssey-build-2, five Harbor trials at once)

`validate_ticket.py`, every ticket, every condition as expected (nothing 0, reference 1, each
known-bad 0 failing its `must_fail` checks; no grader error, tampering flag or exception):

| ticket | conditions | known-bads | validation (min) |
|---|---|---|---|
| RB-01 | 7 | 5 | 10.7 |
| RB-02 | 9 | 7 | 9.2 |
| RB-03 | 11 | 9 | 22.9 |
| RB-04 | 13 | 11 | 18.0 |
| RB-05 | 8 | 6 | 25.4 |
| RB-06 | 12 | 10 | 15.9 |
| RB-07 | 9 | 7 | 11.0 |
| RB-08 | 10 | 8 | 27.5 |

`validate_chain.py --offline --paired`: PASS. The oracle 1 on all eight steps (grade 51-93 s;
RB-08 93 s), nothing done 0 on all eight with clean failures (grade 36-238 s), and the oracle 1 on
all eight fresh tasks (setup 6.4-7.8 s, grade 46-122 s); no grader error, tampering flag or
exception, no internet.

Known-good `tickets/RB-04/known_good/billingsim-exemption-removed.patch`, regenerated for the new
base and validated as RB-04's reference in a copy of the sequence: nothing 0, the variant 1, every
known-bad 0 (18.0 min); `validate_chain.py --offline --only oracle` with it as RB-04's reference: 1
on all eight steps.

`testing/gate_mutations.py` on the new base: 25 of 25 caught. The platform probe RBP-1
(`testing/base_probe`, `validate_ticket.py`): nothing 0, reference 1; it now expects the base
ledger 0000-0002 and checks, as the verifier, that `dispatch_settings` and `endpoint_breakers` are
base tables holding the base's live state (`batch`; t-ember open, sixth open). No grader reads
`dispatch_settings`; every grader read of the system's tables stays under the relkind check of
`relay_helpers.query`. Fact probes P1 to P8: all hold (P4 and P8 need the builder identity, so run
them after `devstack.py state ... RBP-1`).
