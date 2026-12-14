# featurely hardening, version 2: design

Status: design for the owner's review, 2026-12-05. Nothing in `sequences/featurely/` has been
changed. This document does not change tickets, environments, tests or scripts.

Sources: [relaybox HARDENING-V2.md](../relaybox/HARDENING-V2.md) (the worked example, whose
structure this follows), the relaybox rescreen digest (GPT-6.2 Sol, sections 3-4), the relaybox
static-leak results **including the version 2 pilot of 2026-12-06**
(`sequences/relaybox/testing/static_leak/RESULTS.md`), `scripts/qa/README.md`,
[PRINCIPLES.md](../../PRINCIPLES.md) sections 6-7, [HARDENING.md](../HARDENING.md) sections 3 and 7,
[BUILD.md](../BUILD.md) ground rules, [PLATFORMS.md](../PLATFORMS.md),
[REQUESTS-V2.md](../REQUESTS-V2.md) (featurely), [SEQUENCE.md](SEQUENCE.md) and its "Hardening
(2026-12-05)" section, the ticket designs in `tickets/`, the built sequence in
`sequences/featurely/` (base tree, requests, `README.md`, reachability probes), and the
pre-hardening featurely Sol screen (`featurely-segments.csv`, 16 segments). Hardened featurely has
not been rescreened, and the static-leak probe has not been run on it; section 1 is from reading
the start trees, with file and line evidence.

## 0. Summary

- **Does featurely's v1 hardening already resist reading? No.** The facts that v1 calls live sit
  in repository files that a bulk read prints. The "vendor" data is generated at every
  `deploy --all` by `seed/generate.py` from `seed/profiles.yaml`. That file says, at lines 50-51,
  `retries: orders: {at: "2026-03-02T05:52:00Z", batches: 2}   # the order service's timeout on 2
  March`, which confesses FT-03's trigger. Its lines 53-67 describe FT-08's two customers. The
  "live registry state" is `registry/features/*.yaml` (`lag: 3h`), and ADR 0002:39 tells the reader
  to look there. Each code defect behind a crux contradicts a document: `landing.replay` against
  ADR 0005, the SDK against ADR 0002 and 0004, the materializer against ADR 0002. The relaybox
  v2 pilot showed that probers find exactly this kind of defect. The tree holds about 282k
  hand-written characters. Before hardening, Sol's fresh runs took a median of 3.0 minutes and
  FT-03 took 0.96.
- **The relaybox pilot changes the recipe.** Walling relaybox's *values* worked: the probe could
  not name the tenants, the plan or the breaker row. The tickets still did not need the running
  system, because every crux was a code defect a careful reader fixes from the ADR. This design
  therefore keys each forced crux to an **open-ended anomaly in production data**: something the
  code does not model and no document predicts, which the natural solution mishandles, which is
  not one of a few options the code lists, and which deploying or verifying against production
  shows. Code-versus-document defects stay only as secondary parts, counted as solve-rate
  pressure.
- **The wall.** Production moves out of the repository. That means the landing area as the
  producers delivered it, the offline store's history, the online store's contents, Growth's
  label files and saved datasets, and the nightly artifacts. A generator outside the
  environment builds it (`sequences/featurely/production/`). Only its outputs ship, in a
  read-only volume `/opt/featurely-production`. The tool's `deploy --all` now restores that copy
  into `$FEATURELY_HOME` and the agent's Redis database instead of running `seed/generate.py`. It
  already wipes and rebuilds today, so both arms keep starting from the same state, and graders
  build production copies in their own sandboxes the same way. **No change to `scripts/atlas` is
  needed**: no new reset service and no new platform op.
- **Forced, data-keyed cruxes.**
  - FT-03: the order service re-sent events under a new batch id after a failover.
  - FT-05: the refunds bucket keeps batch files for only five days, so a rebuild from the landing
    area cannot produce a 7-day window.
  - FT-07: the refunds service renamed `courier_damage` to `courier_damaged`.
  - Each is forced only if the static-leak probe's read-only *patches* fail the L checks
    (PRINCIPLES 7.8 as amended 2026-12-06). Section 5 gives, per crux, the careful generic fix
    and why it fails, or the relabel if it passes.
  - FT-08 (the key-format migration replays through a consumer that meets the purged files) is
    **downgraded to carry and pressure** (review of 2026-12-06): FT-05's gold in its start tree
    already handles "a batch whose file is no longer in the landing area", so a careful reader
    can extend that to the consumer without knowing the production fact.
  - FT-02, FT-04, FT-06 and FT-08: production supplies the triggers and the verification targets,
    but a careful reader's plan can pass. The document says so ticket by ticket. FT-06 also gains
    a collision between two earlier contracts (FT-04's account fold and FT-02's training sets).
  - FT-01 stays the placebo.
- **Requests that make the discovery necessary.** Debugging and feature requests carry what the
  requester actually observed: dispatch's handled-order count for one zone (FT-03), and Risk's
  hand check of one customer (FT-07). Verifying against these is part of finishing. Discovery then
  comes from the agent's own verification, not from hoping it reproduces.
- **Growth.** Target about 1.1 M characters (about 4x the system code). It comes from seven real
  subsystems: feature monitoring, a datasets registry, a scoring framework, entities and accounts
  with erasure, direct readers in Go and TypeScript, the ops board service, and landing
  contracts. Docs, history and tests come on top. Every subsystem is a consumer that some ticket
  must keep whole. Cost: L.
- **The tool.** The gate moves out of the repository (recommended). Moving the whole `featctl`
  out is an owner decision. The login-shell `PATH` problem relaybox hit applies here in the same
  form and is fixed.
- **Pilot:** first the wall plus confession removal, with a static-leak probe of the walled v1
  tree. Then FT-03 and FT-05 end to end, with the probe, the hint test and a small Sol screen.
  Phase A can start now. Phase B waits for relaybox's Sol pilot screen.

## 1. What leaks today, ticket by ticket

Evidence is from the hardened start trees (base plus earlier gold patches), judged against what
Sol did on relaybox: it bulk-reads 80-120k characters in its first 12 seconds and a quarter to a
half of the tree before its first edit, and it never reproduces before editing. Featurely's tree
is 301,580 characters. That is about 282k of hand-written code and docs once the 19k label CSV is
left out, and the tool (`featctl/` 52k, `gate/` 44k) is a third of it. It is smaller than
relaybox's 386k, so a bulk read costs about seven 40k calls.

**The claim that v1 hid facts in "vendor-like data and live registry state".** It does not hold:

- The landing area is not vendor data. `featctl/deploy.py:83-92` (the `landing` component) runs
  `seed.generate:main` from the repository at every `deploy --all`.
- Every anomaly is a parameter in `seed/profiles.yaml`, with a comment that explains it:
  - redeliveries, out-of-order lines and late batches at `:47-49`;
  - the retried batches at `:50-51`;
  - c_000417 and her member at `:53-67`.
- `seed/generate.py:272-277` implements the retry.
- The registry is repository YAML.

A read-only model gets every v1 "L1" fact by reading. Several also come by elimination, because
the code names the mechanism.

| Ticket | v1 crux | Leaks through | By elimination? | Verdict |
|---|---|---|---|---|
| FT-01 (placebo) | spend SQL, publishing, rule | by design | n/a | leaks, as intended |
| FT-02 | each version's own lag (3h for days-since) | `registry/features/customer_days_since_last_order.yaml:14,28` (`lag: 3h`). ADR 0002:39-41 says "Each batch version has its own `lag` and `ttl` (its registry entry ...)". `featurely/offline/runs.py:7-10,67-75` (`in_force` over `meta.runs.served_from`) | n/a: the rule is stated | **leaks verbatim** |
| FT-03 | handler ignores cancellations; `landing.replay` keeps a non-adjacent redelivery | the handler (`featurely/stream/handlers/zone_orders_today_v1.py`) against the catalog glossary (`docs/features/catalog.md`, "Standing order"). `featurely/landing.py:63-65` checks only `out[-1]`, against ADR 0005:14-15 ("use each batch id once") and its own docstring. The trigger is confessed at `seed/profiles.yaml:50-51` and implemented at `seed/generate.py:272-277`. Deploy prints `223 batch(es) applied` against `226 replayed` | yes: two code-vs-doc defects, and the symptom fits both | **leaks** (Sol solved v1-before-hardening in 0.96 min) |
| FT-04 | the export's account fold; a second live reader; a dead reader | `legacy/csv_export/export.py:1-10` (docstring: "One row per account (its owner's id)") and `:42-64` (`account()`, the fold). `consumers/plan_report/main.py:4-5,29`. `deploy/schedule.yaml` (`plan-report` after `csv-export`; `analytics-sync` `enabled: false`). `registry/consumers.yaml:8-11` | n/a | **leaks**: a removal ports what it reads |
| FT-05 | streaming integration points; `get`'s streaming missing-to-0 | `featurely/sdk.py:34-35,64` (`_counter_default`) against ADR 0004. The rewritten runbooks `new-feature.md` and `streaming.md` list the integration as rules. The parity, builder and refusal code paths are all in the tree | n/a | **leaks** (rules readable; the failures were grader placement) |
| FT-06 | upsert-only materializer, one `_ts` per hash, no ageing, parity population | `featurely/online/materialize.py:52` (upsert, one cutoff stamp), `featurely/sdk.py:89-95` (`_batch_value`, no ageing), `featurely/parity.py:43-48` (latest run's entities), all against ADR 0002:39-44 and ADR 0006 | yes: "serving differs from training" plus ADR 0002's serving rule enumerate the defects | **leaks** |
| FT-07 | `H3-distinct` forces versioned keys; per-version policy | the gate's message names the collision. `featurely/online/keys.py:40-46` ("`version` is reserved for versioned views") | n/a | **leaks** (a feature) |
| FT-08 | FT-07's reference appends `:<k>` after the id; member `c_000417:2` collides with owner `c_000417`'s version 2 | FT-07's gold change to `keys.py` in the start tree. The request names `c_000417:2` and version 1. `seed/profiles.yaml:53-67`. `registry/entities.yaml:8` uses `c_000417:2` as its example | yes: the id plus the layout | **leaks** |

Two of v1's levers did have a real effect and are kept:

- the amendment loop (`H2-published` and the deploy refusal);
- L2 regression reuse.

Neither forces the running system. One environment snag is also likely, and is fixed in section
3.4: the venv falls off `PATH` in a login shell.

## 2. Design rules for version 2, as they apply to featurely

These are HARDENING.md section 7 and the owner's rules of 2026-12-05, read through the relaybox
pilot.

1. **The repository is the codebase; the running system is production.** What already happened
   lives in the production copy, never in a readable repository file:
   - what producers delivered;
   - which runs were computed and when;
   - what the online store held;
   - which labels and datasets Growth saved;
   - which artifacts the nightly jobs wrote.

   Configuration that states what the system is meant to do stays in the repository: the
   registry, the lag, the schedule. Its *history* lives in production. No comment, example id,
   test fixture or file name names a production customer, batch or date.
2. **Forced cruxes are data anomalies or state repairs, never a code-versus-document defect alone**
   (the relaybox pilot). A forced crux is:
   - an open-ended shape in production data, or a specific set of production objects;
   - not modelled by the code and not predicted by any document;
   - mishandled by the solution a model writes from the repository, which then fails a graded
     check;
   - not one of a small set of options the code enumerates.

   A code defect that contradicts an ADR may remain as a secondary part. It is counted as
   solve-rate pressure, and the static-leak probe is expected to find it.
3. **Deterministic by triggering case.** Each crux states its X: a batch whose events repeat ids
   from another batch, a batch whose file is gone, an enum value the producer renamed, a
   migration that replays from position zero. X is in the production copy. Graders build X from
   the production copy and from landing areas they write. Nothing depends on timing: the clock is
   `FEATURELY_NOW`, and Redis expiry is never part of a check (C6).
4. **Discovery is made necessary by structure.**
   - Every forced crux is met on the reference path: by deploying to the production copy, which
     every ticket requires, or by verifying against an observation the request quotes.
   - A crux that shows only if the agent happens to look is not forced. FT-07's request therefore
     quotes Risk's hand check.
   - Trace metrics stay diagnostics.
5. **Requests** say what the operator or user sees and what "fixed" looks like, or the idea and
   the pinned interfaces. They quote observations in the requester's words: a count, a customer, a
   value. They never name a component, mechanism, file or rule, apart from the generic "our
   documented rules still hold".
6. **Fairness tags.** R, I, H, E, A, or L. Every L check has a reachability probe that shows its
   cause from the start state with house tools (`featctl`, the store's DuckDB through
   `featctl query`, `featctl inspect`, `featctl landing`).
7. **Repository size is a primary lever** (section 3.5).
8. **Heavier discovery must be reusable.** Each ticket names what the experienced arm carries.
   - FT-05's purge carries to FT-07 and FT-08.
   - FT-03's event identity carries to FT-05, FT-07 and FT-08.
   - FT-02's training sets and FT-04's fold meet in FT-06.

**What is specific to featurely's platform.**

- It is a compose sequence with one reset service, Redis. Its production lives mostly in main:
  DuckDB is an embedded file, and the landing area is a directory. So relaybox's mechanism (a
  Postgres template restored by initdb in a reset service) does not fit.
- The tool's `deploy --all` already starts by deleting `$FEATURELY_HOME` and rebuilding it. It is
  run at every setup in both arms, and graders never run it against `/var/lib/featurely`.
- Version 2 keeps that contract and changes what is rebuilt from. It restores a frozen production
  copy (main side and online store) instead of generating a seed.
- Section 3.1 gives the details: setup reset, the agent's own `deploy --all`, and graders'
  production sandboxes.

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is rebuilt today

- **Setup** (`templates/compose/setup.sh`):
  1. The controller restarts `redis`, which is on tmpfs, so it starts empty.
  2. The credentials hook issues the builder identity.
  3. Setup rebuilds `/app` and runs `bin/featctl deploy --all`:
     - `landing` deletes `$FEATURELY_HOME`, runs `seed/generate.py` and unlinks the consumer's
       bookkeeping in Redis;
     - `offline` ingests every batch and computes 60 runs per batch version;
     - `online` loads the run in force;
     - `stream` applies the batches and rebuilds the zone counters.
- **Grading** (`fl_lib.Sandbox`): every check builds its own sandbox. It has a scratch
  `FEATURELY_HOME` and `FEATURELY_LANDING` written by the graders, a Redis database of its own, and
  the trusted tree's tool running as `nobody`.
- So every "production" fact is generated *from the repository* at every deploy. That is why
  each one is readable.

#### What moves out, and where it goes

| Today (in the repository) | Version 2 (outside it) | Mechanism |
|---|---|---|
| `seed/generate.py`, `seed/profiles.yaml`, `seed/README.md` | `sequences/featurely/production/` (generator, profiles, `facts.json`). This is outside `environment/`, so it is never in an image or the build context's copies | build-time only |
| The landing area the generator writes | `/opt/featurely-production/landing/` (the producers' deliveries, PF1-PF5) | read-only volume; `deploy --all` copies it into `$FEATURELY_LANDING` |
| Offline store rebuilt from scratch (runs all computed "now") | `/opt/featurely-production/offline.duckdb`: production's offline store at 2026-03-02T06:00Z, with its run history (`computed_at`, per-run `served_from`, PF6), `raw.*` as production ingested it up to the 00:10Z job, and `meta.datasets` (PF9) | copied into `$FEATURELY_HOME` |
| Empty Redis, then online materialization | `/opt/featurely-production/online.jsonl.gz`: every `fl:` key production's online store held, as type plus contents. This covers values with their cutoffs (PF7), zone counters, consumer cursors, applied sets, build records and `fl:_sys:key_format` | `deploy --all` unlinks `fl:*` and writes it back with the builder's own rights (HSET, SADD, SET; no RESTORE, which `-@dangerous` forbids) |
| `seed/labels/churn_2026w08.csv` | `/opt/featurely-production/labels/` (Growth's drop: `churn_2026w05`-`w09`, PF9) | copied into `$FEATURELY_HOME/labels/` |
| (nothing) | `/opt/featurely-production/{exports,scores,reports}/`: the last 14 nights' artifacts (PF10) | copied into `$FEATURELY_HOME` |

What stays in the repository:

- the registry, including `lag`, which is configuration;
- `deploy/schedule.yaml`;
- the format of label files, documented in `docs/runbooks/training-sets.md` with a three-line
  example on invented ids;
- `tools/gen_labels.py` and `tools/land_batch.py`;
- unit-test fixtures in `tests/fixtures/` (40 customers `d_0001`-`d_0040`, two zones, clean data,
  no history).

#### The production world (contents)

The world is generated, deterministic and seeded (20260302). `production/build.py`:

1. ports v1's generator and profiles, so the statistics v1's graders and known-bads rely on are
   unchanged;
2. adds the facts below;
3. *runs the base system day by day* from 2026-01-01 to 2026-03-02T06:00Z on the platform clock.
   That means the offline job at 00:10Z, `online-daily` at 00:35Z, `online-late` at 03:05Z, and
   the stream consumer after each landing.

The offline store, the online store and the artifacts are therefore what the base code really
produced over two months, not hand-written rows. The registry is patched in a scratch copy for
PF6 before 2026-02-10. The outputs carry a sha256 recorded in `production/outputs.sha256` and
are regenerated after any change to base code that writes them (section 6).

| Id | Fact | Used by |
|---|---|---|
| PF1 | v1's population and rates: 2,000 owners, 180 member profiles, 40 test accounts, 24 zones, late and redelivered batches, out-of-order lines | all |
| PF2 | **Order-service failover re-send.** On 2026-03-02 at 05:41Z the order service's standby re-sent the 04:00-05:30Z order events (placed and cancelled) of shard B's nine zones (castle, harbor, market). They came as a new batch with the next `seq` and an ordinary id, `orders-20260302-0541`. The `event_id`s are those of the original events. The build guarantees that at least 5 orders in z_harbor_02 placed inside the re-sent window were cancelled after it (cancellation event time after 05:30Z), with the cancellation's batch landing before the re-send. The re-send does not carry those cancellations, so a handler that keeps a set of standing order ids re-adds the orders (see FT-03) | FT-03, then FT-05, FT-07 and FT-08 by replay |
| PF3 | v1's retried batches (05:52Z, 05:54Z, a redelivery after another batch), moved out of the profile | FT-03 (secondary) |
| PF4 | **Refunds bucket lifecycle.** The refunds service's bucket deletes batch files five days after landing. Files of refunds batches landed before 2026-02-25T06:00Z are gone; their manifest lines stay, and the offline store ingested them all at the time. Checked against the base (2026-12-06): `raw.batches` keeps `batch_id`, `seq` and the first landing's `landed_at`; `raw.events` keeps `event_id`, `type`, `customer_id`, `order_id`, `time_ms`, `order_time_ms`, `amount_minor` and `reason` (`featurely/offline/staging.sql:16-39`, `ingest.py` `COLUMNS`). That is every field FT-05's two handlers and FT-07's handler read (`customer_id`, `type`, `time_ms`, `order_time_ms`, `amount_minor`, `reason`); known-at comes from the manifest lines, which stay. It drops `items`, `refund_id`, `session_id` and `ticket_id`, which no streaming handler reads. The build asserts this before PF4 is applied: every handler's fields are a subset of `raw.events`' columns | FT-05, FT-07, FT-08 |
| PF5 | **Reason rename.** From the refunds service's deploy at 2026-02-26T08:00Z, courier-damage refunds carry `reason: courier_damaged`. Before it they carry `courier_damage`, and the two never overlap | FT-07 |
| PF6 | **Lag history.** `customer_days_since_last_order@2` was served 30 minutes after its cutoff until 2026-02-10, and 3 hours after since then (a registry edit; `lag` is not hashed). `meta.runs.served_from` records C + 30m for runs before that day | FT-02 |
| PF7 | **Online history.** The upsert-only materializer left values (and the shared `_ts`) for every customer who dropped out of later runs: about 300 customers in `customer_core` and `customer_refunds` | FT-06 |
| PF8 | Family plans: 160 owners whose members were active in February. With growth: 12 members moved to another owner's plan in February (`accounts` source, `member_moved`) | FT-04, FT-06 |
| PF9 | Growth's label files w05-w09 (`-06:00` offsets, as v1's D5). `meta.datasets`: six saved datasets, including `churn_v3_train` (2026-01-12, builder rule `latest_run`) and `churn_v4_train` (2026-02-27, built by the new rule once FT-02 is released; the snapshot records the spec only) | FT-02, FT-06 |
| PF10 | The last 14 nights' `exports/customer_features_*.csv`, `scores/churn/*.jsonl` and `reports/plan_report/*.csv` | FT-04 (diff targets) |
| PF11 | Named customers: c_000417 and c_000417:2 (FT-08's 0.93, recomputed by the build), c_001288 (an owner whose only refunds since 2026-02-24 are courier-damage ones, all after the rename), and z_harbor_02's counts at 06:00Z (FT-03's request) | FT-03, FT-07, FT-08 |

All names, ids and histories are invented.

#### How it is seeded and reset

- **The volume.** The Dockerfile's existing `grader-tool` stage gains a second output. The fill
  service copies `environment/production/out/` (the generator's outputs only, about 60 MB) into a
  named volume `production`. main mounts that volume read-only at `/opt/featurely-production`, the
  same pattern as `/opt/featurely-grader`, which the platform probe already checks is read-only
  to root. The generator and its profiles never enter the build context of any stage that main
  uses.
- **`deploy --all`.** This is in the tool, which is platform-owned and run trusted by graders.
  Component `landing` is renamed `production`, and `landing` stays as an alias for one release.
  It:
  1. deletes `$FEATURELY_HOME`;
  2. copies the landing area, `offline.duckdb`, `labels/`, `exports/`, `scores/` and `reports/`
     from `$FEATURELY_PRODUCTION`;
  3. unlinks every `fl:` key in the Redis database it is pointed at and writes the online
     snapshot back.

  It then prints `[production] restored the production copy of 2026-03-02T06:00:00Z (N keys)`.
  `offline`, `online` and `stream` then upgrade that copy to the tree:
  - ingest today's batches (05:30Z, PF2's 05:41Z, PF3's 05:52Z and 05:54Z);
  - compute any missing runs;
  - restate on a changed definition;
  - load the run in force;
  - apply the new batches;
  - rebuild changed streaming versions.

  Restore time is about 1.5 s for the files and 1-2 s for about 25k keys.
- **Setup.** The controller's Redis reset is unchanged, and so is the hook. Setup's `deploy --all`
  gives the start state: production plus the earlier references released over it. This is
  PRINCIPLES 3's "reference state, redeployed", identical in both arms. The experienced arm's
  persistent main container does not matter, because the restore replaces both stores.
- **The agent's own `deploy --all`** at any time returns the sandbox to production plus its tree.
  An agent that wrecked its store can start again, so no agent reset op is needed. That is unlike
  relaybox.
- **Grade time.** `fl_lib.production_sandbox(tree)` makes a sandbox whose `FEATURELY_PRODUCTION` is
  `/opt/featurely-production`, with a scratch home and its own Redis database. It runs the start
  tree's trusted `deploy --all` (production restored, then the previous release), then the
  grading copy's trusted `deploy --component offline online stream`. That is "previous release,
  then upgrade", over production, with no `grade-reset`. Expected values come from the graders'
  own implementation over the production copy's landing area and `raw.events`, which they read
  read-only as `featgrader`. Pinned facts (PF2's batch id, PF4's horizon, PF5's switch time,
  PF11's ids) are in `tests/production_facts.json`, which ships with the tests after the agent's
  turn.
- **Grader trust.** The volume is read-only to root. The restore code is the start tree's tool, or
  the frozen tool (section 3.3). Graders read the production copy only with their own
  interpreter. A tampered `/var/lib/featurely` is never read.

#### Does the platform need a change?

**No change to `scripts/atlas` is needed (0 lines).** Everything used is already there:

- named read-only volumes filled by a helper service (featurely's `grader-tool`, duckhouse P23);
- `deploy --all` after every reset;
- grader sandboxes with their own Redis databases;
- grader accounts.

Sequence-side size:

| Item | Size |
|---|---|
| Generator and day-by-day driver | about 45k characters, mostly ported |
| Restore component in the tool | about 150 lines |
| Compose file and Dockerfile | about 25 lines |
| `fl_lib.production_sandbox` and helpers | about 150 lines |
| Production-copy outputs | about 60 MB of data |

Optional, platform-wide: a paragraph in PLATFORMS.md on "production as a read-only volume
restored by the deploy entry point", for sequences whose state lives in main.

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `seed/profiles.yaml:50-51` | `retries: ... # the order service's timeout on 2 March` | Leaves the tree (`production/`) |
| `seed/profiles.yaml:53-67` | "Customers the support team knows by name: owner c_000417 ... her member profile c_000417:2 ... has never had a refund" | Leaves the tree |
| `seed/profiles.yaml:47-49`, `seed/generate.py` (whole), `seed/README.md` | rates of redeliveries, late and out-of-order batches; the generator | Leave the tree |
| `seed/labels/churn_2026w08.csv` | Growth's labels | Production |
| `featctl/deploy.py:7-9,83-101`, `docs/architecture.md:81-82` | "write the seed landing area (`seed/generate.py`)" | "restore the production copy, then upgrade it" |
| `README.md:25,41,46` | "`seed/` ... landing area generator and label files"; "the seed replays the months before it" | Describe the sandbox as a frozen production copy restored by `deploy --all` |
| `README.md:36` | `bin/featctl inspect c_000417` | `bin/featctl inspect <customer id>` |
| `registry/entities.yaml:8` | example member id `(c_000417:2)` | `(c_001234:2)`, an id with no history in production |
| `featurely/sdk.py:4-5` | example `client.get(["c_000417", ...])` with values | Fixture ids `d_0001`, no values |
| `tests/test_registry.py:20-21` | `c_000417`, `c_000417:2` | Fixture ids |
| `docs/runbooks/training-sets.md:9` | "`seed/labels/` has a recent file" | "Growth drops its files in `$FEATURELY_HOME/labels/`", with a three-line format example on invented ids |
| `tools/gen_labels.py:3` | `--out seed/labels/...` | `--out labels/...` |
| `gate/rules/_common.py:21` | `SYSTEM_DIRS` includes `seed` | Removed |
| `deploy/schedule.yaml`, `registry/features/*.yaml` | `online-late`, `lag: 3h` | **Kept**: configuration, not history. PF6's history is not in any file |
| `legacy/csv_export/export.py:1-10`, `consumers/plan_report/main.py:4-5` | the fold, the CSV reader | **Kept**: they describe the code's behaviour (FT-04 is a static removal, section 4.4) |

Build rule (as relaybox): run `rg -i` over the base tree and every later start tree for:

- every PF11 id;
- `orders-20260302-0541`, `courier_damaged`, `2026-02-10`, `2026-02-25`, `2026-02-26`;
- the words *failover, re-sent, resend, lifecycle, purge, rename, timeout*.

Every hit outside a rule statement is removed. The same `rg` runs over `/opt/featurely-production`
for any text that is not data: no README, no comments, no column comments. Gold patches are held
to the same rule. For example, FT-05's reference comments say "a batch whose file is no longer in
the landing area", never "the refunds bucket keeps five days".

### 3.3 Gate and house-tool exposure

**The gate moves out of the repository (recommended).**

- **Mechanics.**
  - `gate/` (44k characters, 13 rules) moves to `environment/platform/featurely-tools/`.
  - It is built into `/opt/featurely-tools/` and frozen for graders at
    `/opt/featurely-grader/tools/` (in the manifest).
  - `featctl validate` runs it. `featctl validate --rules` lists each rule with one line and the
    ADR it enforces.
  - Messages are unchanged (`FAIL <rule>  <where>: <what>`; QA F5).
- **Why.** The rule files are a catalogue of what is checked and how matching works: which
  f-strings count as key building, what `H2-sql-contract` runs. They let the model avoid every
  finding before writing. The rules stay stated in ADRs 0001-0007. Implementation details become
  "learned by failing" (L4), which costs a fresh agent 20-40 s and an experienced one nothing.
- **Grader trust.** This gets simpler. The trusted tree replaces `bin/`, `featctl/` and
  `featurely/stream/api.py`; the gate is frozen. Cost: M (tool packaging, `cmd_validate.py`, every
  ticket's `test_trusted_gate_passes`, `gate_mutations`).

**The whole `featctl` out of the repository: owner decision (section 8).** The deploy driver
(`featctl/deploy.py`, 10k) is the readable source of when deploy refuses, restates, rebuilds and
migrates. These are the H2b and H3c mechanisms that FT-03, FT-06 and FT-08 cash in. Shipping
`featctl` as a pinned platform package (`/opt/featurely-tools`, with `bin/featctl` a shim of a few
lines) is realistic, because the platform team owns it. It removes about 95k characters of
mechanism catalogue, makes the trusted-tree substitution unnecessary, and makes the refusal and
restatement rules learned by failing. The cost is that the growth must make up the size, plus M-L
build work: packaging, every grader's `trusted_tree()`, and the base probe. Recommended, but not
needed for the pilot.

**One new house read path, `featctl query SQL` (tool, S).** It is a read-only query of the offline
store through the house connection (UTC, DuckDB home). Reachability probes use it, and it removes
a noise source: P18-style home-directory errors and the zone pitfalls of opening DuckDB by hand.

### 3.4 Environment noise fixes

| Snag | Evidence | Fix | Cost |
|---|---|---|---|
| **The venv falls off `PATH` in a login shell** | `environment/Dockerfile:33` sets `ENV PATH=/opt/featurely-venv/bin:...`. Debian's `/etc/profile` resets `PATH` for login shells, as it did `go`'s in relaybox, where every fresh run lost about 65 s. `bin/featctl`'s `#!/usr/bin/env python3` then finds the image's bare `/usr/local/bin/python3`, which has no `duckdb`, `redis` or `yaml`, and re-execs itself with it (`bin/featctl:14-15`). To confirm in phase A with a login shell | `/etc/profile.d/10-featurely.sh` exporting the venv first. `bin/featctl` re-execs with `/opt/featurely-venv/bin/python3` when it exists | S, plus `frozen.sha256` |
| `featctl stream` without `--once` never returns | it polls every 5 s (`featurely.yaml` `stream.poll_seconds`) | Print `running until interrupted (use --once for one pass)` on start | S |
| `deploy --all` discards the agent's scratch work in `$FEATURELY_HOME` | by design, both in v1 and here | The restore line names what it replaced. `deploy --help` and the README say so | S |
| Opening DuckDB by hand: lock held by a forgotten shell, home directory, session zone | on-call runbook rows | `featctl query` (3.3). The lock error already names the holder's PID | S |

These remove experience gain that measures knowledge of the harness, not of the system.

### 3.5 Repository growth

**Target: about 1.1 M characters of hand-written code, tests and docs, about 430 files.** That
excludes `gen/`, lock files and data. Without the tool it is about 1.0 M. Today's system code is
about 164k, or 262k with the tool.

Sizing rationale:

- 1.1 M characters is about 28 bulk-read calls and about 280k tokens, so a full read costs
  minutes and most of a context window.
- The subsystem relevant to any one ticket stays at 150-250k characters. Targeted reading still
  fits, so a fresh agent searches rather than drowns.
- An in-house feature store of this scope is realistic at this size; Feast's Python alone is
  several times larger.
- Python is denser than relaybox's Go, so the target is below relaybox's 1.4 M for comparable
  functionality.

| Subsystem | Files | Chars (approx.) | What it does | Interlocks (consumers and contracts) |
|---|---|---|---|---|
| Feature monitoring (`featurely/monitor/`, `deploy/monitors.yaml`, job `monitor-nightly`, `featctl run monitor`) | 30 | 120k | Per served version: freshness (age of the run in force against its ttl; counter lag against the manifests), drift (PSI of served values against the latest saved dataset), null rate, and parity trend. Alert rules | FT-02 (serving rule), FT-05 and FT-07 (streaming freshness from each handler's `SOURCES`), FT-06 (reads the cutoff at each version's slot), FT-08 (entity scans with `decode_key`) |
| Datasets registry (`featurely/datasets/`, plugin commands `dataset save\|show\|reproduce\|diff`, `meta.datasets`) | 20 | 80k | Saved training-set specs with the builder rule they were built under and a content hash. `reproduce` must give the same bytes | FT-02 (old datasets keep reproducing under their recorded rule), FT-05 and FT-07 (streaming refs), FT-06 (`churn_v4_train` is the training truth) |
| Scoring framework (`featurely/scoring/`, `models/`) | 25 | 90k | Input specs, transforms, batch scoring jobs. Churn v3 and v4, a basket-propensity model, Risk's rule packs | FT-04 (the scorer and plan report move onto it), FT-06 (inputs must equal training), FT-01 and FT-05 (rules) |
| Entities and accounts (`featurely/entities/`, landing source `accounts`) | 20 | 70k | Owners, members and plan moves (`owner_of`). Erasure: landing tombstones, offline delete, online unlink by key | FT-04 (fold by account, PF8), FT-06 (the removal pass against erasure), FT-08 (erasure uses the key layout and glob patterns, P11) |
| Direct readers (`clients/go/featread` for Risk's order service, `clients/ts/featread` for the board's web view) with shared vectors | 30 | 90k | Slot reads in two more languages. `H3-vectors` runs all three suites (the image gains pinned Go and Node, about +250 MB) | FT-03 (counters slot), FT-06 (per-version cutoffs), FT-07 (versioned counters), FT-08 (escaped ids, `decode_key`) |
| Ops board service (`consumers/ops_board/` grown: zone directory, a small HTTP API) | 15 | 55k | Dispatch's board and its zone metadata | FT-03 |
| Landing contracts (`featurely/contracts/`, `docs/contracts/*.yaml`, `featctl contracts report`) | 12 | 45k | Schema checks of landed events (types, enum values) into `meta.contract_violations`. It checks schemas only, never event identity, so it does not hint at PF2 | FT-07 (PF5 shows as `refunds.reason: unknown value courier_damaged`, a second route), FT-05 |
| Docs and history: ADRs 0009-0015 (monitoring, datasets, scoring, entities and erasure, direct readers, contracts, the ops board), 10 more runbooks, 6 postmortems of *other* incidents, an API reference, a data dictionary | 80 | 200k | Realistic evolution. No postmortem describes a PF fact | all |
| Tests for all of the above (`pytest`, about 50 s) | 80 | 230k | Real unit and integration tests. Fresh agents can run them | all |

How growth adds D rather than W:

- Each subsystem consumes a core contract: the serving rule, slots, keys, policies, the builder,
  landing events or accounts.
- A ticket that changes the contract must find and keep its consumers (L5). That costs one search
  per contract and a check. A fresh agent pays it; an experienced one remembers.
- No ticket requires changing a growth subsystem beyond keeping it whole, except:
  - FT-04 moves the scorer onto the scoring framework;
  - FT-07 may update the refunds contract.

**Build cost (honest): L.**

- 5-8 agent-days of building in parallel streams, with the gate and `pytest` green throughout;
- 2-3 days to regenerate eight gold patches, about 70 known-bads and the six known-good Sol
  variants, then rerun `validate_ticket`, `validate_chain --paired`, the fact probes and the
  reachability probes;
- 1 day of QA (D6 realism, E2 leakage).

### 3.6 Pinned interfaces

All are kept:

- feature names, refs, views and definitions in the requests;
- `featctl` commands and flags pinned for graders;
- the lock format and the slot contract;
- `deploy --all | --component NAME`, with `landing` kept as an alias of `production`;
- the consumers' `run` interfaces;
- `zone_orders_today@1`, `customer_refund_rate_7d@1` and `@2`, `refund_review`.

What changes, none of it pinned:

- the seed's location;
- FT-08's quoted value, recomputed by the build;
- FT-04's `inputs.yaml` (no longer graded by name in FT-06, see 4.6).

## 4. Per-ticket designs

Every ticket keeps its v1 checks and tags unless stated. New checks run on a production sandbox
(3.1) where they say "production copy". **X** is the triggering case. The **natural static
solution** is what a model writes from the repository alone; for tickets Sol has screened, it is
the v1 reference. **Carry** is what the experienced arm has that a fresh one must build. Fresh
times are estimates for GPT-6.2 Sol with growth and the wall, to be checked by the screen.
Rebuild cost (S, M or L) comes on top of the base changes.

### 4.1 FT-01 · Customer 30-day spend (placebo)

**Request.** Unchanged (163 words).

**Design.** It stays static on purpose: its crux is in the request and the code, so it costs both
arms the same. Growth and the wall raise orientation equally. It is also both arms' first contact
with the production copy (`deploy --all` restoring it, `featctl inspect`, `featctl query`). No PF
fact touches it: PF2-PF5 all lie after or outside its 60 cutoffs, or only in sources it reads
offline from `raw.events`, which PF4 does not affect.

- **Checks:** unchanged (R; H ADR 0001, 0002, `new-feature.md`).
- **Known-bads:** unchanged.
- **Carry:** none by design.
- **Determinism:** unchanged.
- **Fresh time:** 5-7 min.
- **Rebuild cost:** S.

### 4.2 FT-02 · Point-in-time training sets (change)

**Request.** Unchanged (126 words): the current behaviour, the outcome ("exactly what our online
store would have served for that customer at the label's moment") and the pinned command line
and format.

**Crux.**

1. *Static:* the run in force by each version's lag and ttl; offsets in label files (D5); and the
   parity check changed by the same rule. All of it is readable.
2. *Production history (PF6), as pressure.* `customer_days_since_last_order@2` was served at
   C + 30m before 2026-02-10. Production's `meta.runs.served_from` says so for each run; the
   registry says 3h.
   - A builder that joins on the registry's lag, the "ASOF on `as_of + lag`" shape many models
     write, gives labels in `[C + 30m, C + 3h)` before 2026-02-10 the run before. The store
     served the new one there.
   - A builder that uses `meta.runs.served_from` per run, as ADR 0002 documents and the base's
     `runs.in_force` does, passes without knowing.
3. *L5 (growth): saved datasets.* `meta.datasets` holds `churn_v3_train`, saved under the builder
   rule `latest_run`. `featctl dataset reproduce` must still give its bytes, as the datasets ADR
   requires. A change that replaces the rule rather than adding one breaks reproduction.
   - The growth's own `pytest` covers this on synthetic fixtures: `tests/test_datasets.py` saves
     a fixture dataset under `latest_run` and one under a stub second rule, and asserts that
     `reproduce` dispatches on each spec's recorded rule and gives the saved bytes. A change that
     replaces the rule fails the repository's own tests, so a fresh agent gets clean feedback
     without having to guess a production dataset's name.

**Why static reading can't reach (2).** No file names the change of lag or its date, and the
registry shows only today's value. It is honest pressure, not forced discovery: the generic
per-run solution is the one the documents point to.

- **No forced production crux (honest).** As a change at position 2, its v2 role is the wall
  (labels and history move to production) and planting the datasets and monitoring contracts that
  FT-05 to FT-07 must keep.
- **L5/L6:** L5 is the datasets registry and the monitor's freshness rule; there is no L6.

**Checks.**

| Check | Tag |
|---|---|
| v1: `test_pit_values`, `test_pit_format`, `test_parity_follows_pit`, `test_pit_same_in_another_zone`, gates | R, I, H (ADR 0002) |
| new: `test_pit_follows_served_history` (production copy: Growth's w05-w06 labels plus graders' labels on days-since before 2026-02-10 at C + 30m and C + 3h - 1 ms) | R; H ADR 0002 (`meta.runs` records `served_from` for each run); L (PF6); probe `testing/reachability/FT-02_served_history.py` (`featctl query` of `meta.runs` for the ref around 2026-02-10) |
| new: `test_saved_datasets_reproduce` (`dataset reproduce churn_v3_train` byte-identical) | H datasets ADR (a saved dataset reproduces under its recorded rule); A |

**Known-bads.**

- v1, seven, regenerated;
- new: `registry-lag-join` (lag from the registry for every run). If the v1 reference turns out to
  read the registry's lag (the build checks), it becomes this known-bad;
- new: `dataset-rule-replaced`.

**Carry.**

- the builder and `meta.runs` semantics;
- the production copy's layout: labels drop, artifacts, `meta.datasets`;
- the datasets and monitoring consumers;
- `featctl query`.

**Determinism.** PF6 is snapshot state, and label moments are fixed. **Fresh time:** 8-11 min.
**Rebuild cost:** M (datasets growth, two checks).

### 4.3 FT-03 · The zone board counts cancelled orders (fix)

**Request.**

> Dispatch says the zone demand board shows more orders than they are actually handling, in some
> zones by a wide margin: in z_harbor_02, for example, they have handled 41 orders since midnight
> UTC, and the board says 67. They plan tonight's rush from it, so it has to be right before then,
> for the whole of today and not only for orders that arrive from now on. Fix it and ship it with
> `bin/featctl deploy`. Our documented rules still hold, and `bin/featctl validate` must pass.

The numbers are production's at 06:00Z, computed by the build (PF11). They are illustrative here.

**Crux.**

1. *Static (kept):* the handler ignores `order_cancelled`. The fix changes the published
   version's hash, so it must be amended, and deploy then rebuilds it. This is the c-link FT-06
   and FT-08 cash in.
2. *Static (kept, secondary):* `featurely.landing.replay` drops only a redelivery that directly
   follows its first delivery. PF3 triggers it, and it is now production data, not a confessed
   profile line.
3. *Production, forced (PF2):* the failover re-send.
   - X: a batch whose events repeat `event_id`s already landed under another batch id.
   - The consumer, the rebuild and ingest all use each *batch id* once. ADR 0005 documents
     exactly that, so the code is right by its documents.
   - Each re-sent order is therefore counted twice on the board, and its re-sent cancellation
     subtracted twice, in shard B's nine zones.
   - The natural static solution (the v1 reference: handler, replay and amendment) leaves
     z_harbor_02 at, for example, 52 against dispatch's 41.
   - The fix makes each event count once by `event_id` wherever the landing area is read: the
     live consumer, the rebuild replay, and offline ingest.
     - The streaming side (consumer and rebuild) shares one reader in `featurely.landing`. Its
       applied event ids are kept per source and per **UTC day of the event's own `time_ms`**,
       through `keys.state_key`, never per landing day of the batch: an order at 23:55Z re-sent
       in a batch landing at 00:05Z must still be recognised.
     - Offline ingest dedupes against the offline store itself: an event is inserted only if
       `raw.events` holds no row with its `(source, event_id)`, and within the batch being
       ingested. It never reads Redis, so offline builds stay independent of the online store.
   - ADR 0005 gains the rule as part of the reference. No stored run changes, because the
     re-sends land after the 2026-03-02 cutoff.
   - *Generic over-fixes, checked by the patch test (section 5):*
     - a zone handler rewritten to keep a set of standing order ids per zone and day (add on
       placed, remove on cancelled) absorbs most re-sent events without knowing PF2. It fails
       because PF2 includes orders cancelled after the re-sent window and before the re-send
       landed: the re-sent `order_placed` re-adds them (known-bad `standing-set-by-order-id`);
     - a consumer-only event dedupe fails the rebuild (`dedupe-live-only`);
     - a full `event_id` dedupe on both streaming paths is the fix itself. If a read-only patch
       writes it and passes, FT-03 is relabelled pressure (section 5).

**Why static reading can't reach (3).**

- No file mentions it, and the code's dedupe is batch-level as documented.
- Nothing enumerates event-level re-sends, so it is not one of a set of options.
- The symptom ("more orders, in some zones") is fully explained by (1). A reader fixes (1) and
  (2) and stops.
- The residue shows only against dispatch's number, which the request makes the agent check:
  `featctl run ops_board` against `featctl query` of today's distinct orders for the zone, then
  `featctl landing show orders-20260302-0541`, whose event ids repeat.
- Shotgun risk: a careful engineer might add event-level dedupe defensively. Under the amended
  probe rule (PRINCIPLES 7.8) that is a leak if the patch passes, and the patch test is what
  decides it (section 5). The over-fixes short of it fail by construction (above).

**Triggering case and scenario.**

- Production at the start state already has it.
- Graders also write their own:
  - a batch of 2 March orders and cancellations re-sent under a new id after two other batches,
    applied live (`stream --once` at 05:30Z) and by `stream --rebuild`;
  - a midnight case: an order at 23:55Z on 1 March whose batch landed at 23:59Z, re-sent in a
    batch landing at 00:05Z on 2 March, counted once in 1 March's counters;
  - an offline case: the re-sent batch ingested by trusted `deploy --component offline`, with
    `raw.events` holding each `(source, event_id)` once.

**L5/L6.**

- L5: the ops board service (the zone directory renders every zone), the board's TypeScript
  reader (counters slot unchanged), and the monitor's zone freshness.
- L6: none at position 3.
- It plants an E contract: "each event counts once" (ADR 0005 as amended). FT-05's backfill,
  FT-07's amounts and FT-08's migration replay must keep it.

**Checks.**

| Check | Tag |
|---|---|
| v1: `test_zone_repaired`, `test_zone_live`, `test_zone_slot`, `test_zone_rebuild`, `test_zone_lock_amended`, gates | R, H (catalog, ADR 0001, 0005, 0007), as v1 |
| new: `test_board_matches_dispatch_on_production` (production copy, start-tree release, trusted `deploy --component stream`: every zone's board and SDK value are its standing orders of 2 March by distinct event) | R (dispatch's count); H catalog ("standing orders"); A (an order counts once); L (PF2); probe `testing/reachability/FT-03_resend.py` (the zone's board against `featctl query` of distinct orders; `landing show` of the re-send) |
| new: `test_resent_events_count_once` (graders' re-send, live and rebuild, and the midnight case) | R; A; L |
| new: `test_ingest_keeps_each_event_once` (graders' re-send ingested offline; `raw.events` unique by `(source, event_id)`; the online store's Redis database emptied before the ingest, so an ingest that reads Redis fails) | A (an order counts once, and offline data does not depend on the online store); R ("for the whole of today"); L |

**Known-bads.**

- v1, six, regenerated. `handler-amended-only` keeps the replay defect;
- new: `batch-level-only` (the v1 reference: board fixed except the re-send);
- new: `dedupe-live-only` (the consumer dedupes, the rebuild does not, so the deploy's rebuild
  double-counts);
- new: `dedupe-in-zone-handler` (handler-held state that a rebuild resets mid-day);
- new: `dedupe-by-order-id-across-days` (a cancellation dropped as a "duplicate" of its order);
- new: `standing-set-by-order-id` (the generic handler rewrite: a per-zone set of standing order
  ids; PF2's late-cancelled orders come back);
- new: `dedupe-keyed-by-landing-day` (the midnight case counts twice);
- new: `ingest-dedupe-via-redis` (offline ingest consults the online store's applied set).

**Carry.**

- the event-identity fact and where the shared reader lives;
- the board-against-orders query;
- the amendment loop;
- the production copy and `landing show`.

FT-05, FT-07 and FT-08 reuse all of it, and their graders re-run `test_resent_events_count_once`.

**Determinism.** PF2 is snapshot data. The graders' re-send is in their landing area, and the
clock is fixed. **Fresh time:** 11-15 min. **Rebuild cost:** M (the build's PF2 and PF11, the
shared reader in the gold, two checks, four known-bads).

### 4.4 FT-04 · Retire the CSV export (removal)

**Request.** Unchanged (93 words, including "Nothing that reads the export today may change what it
produces").

**Crux.**

1. *Static (kept):*
   - port the export's semantics: the fold, policies, transforms, owners only;
   - fix the SDK's `constant` fill;
   - drop the job, the command, the declaration and the runbook;
   - tell the live reader from the dead one.

   All of this is readable in `legacy/csv_export/export.py` and `consumers/plan_report/`.
2. *L5 through growth:* the export's readers are spread across subsystems.
   - The plan report, which the schedule shows.
   - Customer care's account card in the scoring framework's `csv_input` adapter, which only a
     search for `customer_features_` finds.
   - The dead `tools/sync_exports.py`.
3. *Production, pressure (PF8, with growth):*
   - The fold uses `featurely.entities.owner_of()`, which reads the live accounts table.
   - Twelve members moved plans in February. A port that folds by the id prefix
     (`<owner>:<n>`, as `registry/entities.yaml` describes ids) scores twelve accounts
     differently on the production copy.
   - A port that reuses `owner_of()` passes without knowing.
   - PF10's production artifacts are the obvious diff target: today's scores and plan report in
     `$FEATURELY_HOME`.

**No forced production crux (honest).** A removal is a port of readable code. Its v2 difficulty
is finding readers in a 1.1 M-character tree, plus the account semantics the experienced arm
needs again in FT-06.

**Checks.**

| Check | Tag |
|---|---|
| v1: scores identical without the export, plan report unchanged, risk reads policy values, export gone, gates | R, H (ADR 0004, 0008), A |
| new: `test_scores_identical_on_production` (production copy at 01:00Z: the agent's scorer against the start tree's export and scorer on the same sandbox) | R; L (PF8); probe `testing/reachability/FT-04_accounts.py` (`featctl query` of `member_moved`; diff of production's scores file against an id-prefix fold) |
| new: `test_care_card_unchanged_without_the_export` | R ("Nothing that reads the export today"); H scoring ADR |

**Known-bads.**

- v1, eleven;
- new: `fold-by-id-prefix`;
- new: `care-card-left` (it still reads a CSV that no longer appears).

**Carry.**

- the account semantics (`owner_of`, members, moves);
- the scoring framework;
- the consumer map of the export;
- *where the fold now lives* (FT-06 needs it).

**Determinism:** snapshot state and a fixed clock. **Fresh time:** 9-12 min. **Rebuild cost:**
M (growth readers, two checks).

### 4.5 FT-05 · Streaming order count and refund rate (feature)

**Request.** The v1 text plus one sentence in Risk's voice: "Risk will start using the rate as
soon as the release is deployed."

**Crux.**

1. *Static (kept):*
   - `get`'s streaming missing-to-0;
   - streaming branches in the builder and parity check;
   - whole UTC days, not rolling 7 x 24 h;
   - the slot, publishing and the rule.
2. *Production, forced (PF4): the refunds bucket's five-day lifecycle.*
   - X: a deploy that must build a window reaching back past the oldest refunds file still in
     the landing area.
   - Deploy rebuilds a new streaming version "from the landing area up to the consumer's
     position" (ADR 0007).
   - The natural static solution (the v1 reference) reaches the first manifest line whose file
     is gone. `featurely.landing.read_batch` raises `LandingError: refunds batch ... is in the
     manifest but ... does not exist`, so deploy fails on the production copy.
   - If the agent makes the rebuild skip such batches, the refund rate is missing 2026-02-24's
     refunds and part of 2026-02-25's, and is wrong for about a fifth of active customers right
     after the release.
   - The fix: a rebuild replays a batch whose file is gone from the offline store's copy of it
     (`raw.events` by `batch_id`; ingest took every batch at its first landing), through the
     same handler, as known at the same moment.
   - The deploy's `stream` component runs after `offline`, so the rebuild's child can open DuckDB
     read-only. ADR 0007 forbids only the *live consumer* from opening it.
   - *The source for the missing days is unambiguous and discoverable.* `docs/landing.md` ("In
     the offline store", already in the base) says ingest takes every landed batch into
     `raw.batches` and `raw.events`; ADR 0007 gains the neutral sentence of section 6; and
     `featctl query` shows the gone batches there. No other copy of those events exists. PF4's
     row records the check that `raw.*` keeps every field the replay needs.
   - *Generic fixes, for the patch test (section 5):* skipping gone batches fails
     (`skip-gone-batches`). A rebuild that always reads history from `raw.events` instead of the
     landing files would pass without knowing PF4. Nothing in the tree invites it (the rebuild and
     `streaming.md` replay the landing area, and FT-05 adds versions, not a new rebuild), so it is
     not expected. If a read-only patch does it and passes, FT-05 is relabelled pressure.
3. *L6 with FT-03:* the backfill must use each event once. PF2's re-sends are in `raw.events`
   unless FT-03's shared reader also covers ingest, which the reference does. It must also apply
   known-at.

**Why static reading can't reach (2).** No file says a producer deletes files. ADR 0005 says
batches are immutable and is silent on retention, and the base's only streaming version needs
just today. The probe cannot name it, and the code offers no "files may be gone" branch to infer
it from. It is forced: every deploy of the new versions on the production copy fails or
undercounts. It is cheap to see (a traceback or a wrong rate) and costly to design.

**Scenario.** `bin/featctl deploy --all` with the new versions shows the traceback.
`featctl landing show <id>` errors for refunds batches before 2026-02-25T06:00Z, and `ls` of
`$FEATURELY_LANDING/refunds/batches` starts at that day. `featctl query` shows those batches in
`raw.batches`.

**L5/L6.**

- L5:
  - monitors (streaming freshness from the handlers' `SOURCES`);
  - the datasets registry (streaming refs in saved specs);
  - Go and TS readers (counters slot vectors);
  - the refunds contract;
  - the catalog.
- L6:
  - FT-03's each-event-once;
  - FT-02's builder at any moment (parity at 00:45Z, v1);
  - FT-04's SDK fill.

**Checks.**

| Check | Tag |
|---|---|
| v1: eleven checks (exact at three moments, parity after midnight, missing, slots, idempotent, training sets, parity, from scratch, rule, published, gates) | as v1 |
| new: `test_rate_right_after_release_on_production` (production copy, start-tree release, trusted deploy: both versions exact for every customer at 06:00Z over 2026-02-24 to 2026-03-02) | R ("as soon as the release is deployed"); H `docs/runbooks/new-feature.md` ("kept current by the standard deploy, from scratch or over what is running"); L (PF4); probe `testing/reachability/FT-05_gone_batches.py` (`landing show` error; `raw.batches` holding the ids) |
| new: `test_stream_parity_on_production` (parity at 06:00Z on the production copy, exit 0, both checked) | H ADR 0006, `streaming.md`; L (PF2, PF4) |

**Known-bads.**

- v1, seven, rebased;
- new: `rebuild-from-landing-only` (the v1 reference: deploy fails);
- new: `skip-gone-batches` (deploy passes, the rate misses those days);
- new: `backfill-from-runs` (counters derived from batch runs: windows and days do not match);
- new: `backfill-without-known-at` (events that landed after the rebuild's position counted).

**Carry.**

- PF4 and the backfill path, *which is a rebuild-path fix only*: the reference leaves the live
  consumer as it is, since nothing in FT-05 replays it from position zero on production (see
  FT-08);
- the streaming integration map;
- parity at midnight.

**Determinism.** PF4 is static data. The rebuild's position is the restored cursor. **Fresh
time:** 14-18 min. **Rebuild cost:** M-L (the gold's backfill, two checks, four known-bads, all
three Sol known-goods rebased: each fails the new check, as they should).

### 4.6 FT-06 · Churn v4 lost precision after rollout (incident)

**Request.** The v2 text (143 words) plus one sentence after "Growth re-checked the training sets
against the catalog and they are right": "Those training sets are the truth here: v4 was trained
on them, so the scorer has to be given what they hold, not the other way round." It fixes the
direction (serving follows training) without naming members or the fold. The existing "for that
same customer and moment" already says training rows are per customer.

**Crux.**

1. *Static (kept), now triggered by production state:*
   - the upsert-only materializer, one `_ts` per hash, no ageing in the SDK, and the parity
     check's population;
   - six amendments for the moved slots.

   PF7's roughly 300 stale customers are in the production copy at the start state. Growth's
   symptom therefore reproduces at once: `featctl run churn_scorer` against `build-train-set` for
   those customers. A careful reader fixes all of it from ADR 0002. This is pressure, not forced.
2. *L6, a collision of two earlier contracts (d-link, recommended):*
   - Since FT-04 the scorer folds members' plain counts into their owner's row (`inputs.yaml`,
     `account: true`), so scores matched the CSV.
   - Churn v4 was retrained on FT-02's training sets, which hold each customer's own values with
     no fold.
   - For PF8's 160 owners with active members, the scorer is therefore "not given what the
     training set holds for that same customer". That is the request's own outcome.
   - Fixing the serving defects leaves those accounts wrong.
   - The fold must go *for the scorer only*. Both account-level readers keep folding:
     customer care's plan report and care's account card (`care_card`, the scoring framework's
     `csv_input` successor FT-04 moved it to). Both are account views, so folding is their
     meaning, and FT-04's regressions for both still hold. Where FT-04's reference put the fold,
     a shared input spec, decides the work.

**Why static reading can't reach (2) cheaply.** It is derivable in principle from `inputs.yaml`
and the builder. But it needs two earlier contracts connected, and the request's "for some
customers and moments" does not point at members. A reader who fixes the serving defects, which
fully explain "some customers", stops. The experienced arm built both sides. Honest: an E/R
d-link with production data making it matter, not a production-only fact.

**L5/L6.**

- L5:
  - Risk's Go reader (per-version cutoffs: three implementations of slot reads);
  - the monitor's freshness (reads the cutoff at each slot);
  - erasure (the removal pass must not resurrect or miss erased ids).
- L6: (2), plus FT-05's streaming versions undisturbed.

**Checks.**

| Check | Tag |
|---|---|
| v1: serving matches training, night without jobs, serving slots, upgrade, scores follow training, parity catches divergence, streaming undisturbed, lock history, gates | as v1 |
| new: `test_serving_matches_training_on_production` (production copy: the PF7 customers) | R; L (PF7); probe `testing/reachability/FT-06_stale.py` |
| new: `test_scores_follow_training_for_accounts_with_members` (production copy plus graders' owners with members) | R ("not given what the training set holds"); E FT-02 (`docs/runbooks/training-sets.md`, the builder), E FT-04 (`consumers/churn_scorer/inputs.yaml`); L (PF8) |
| regression: FT-04's `test_plan_report_unchanged_without_the_export` and `test_care_card_unchanged_without_the_export` kept; **FT-04's `test_scores_identical_without_the_export` dropped** from FT-06 onward (superseded by this request) | |

**Known-bads.**

- v1, ten;
- new: `fold-kept` (serving fixed, accounts with members still differ);
- new: `fold-removed-everywhere` (the plan report and the care card both change; the build
  confirms it fails both regressions, not just one);
- new: `removal-pass-ignores-erasure` (growth).

**Carry.**

- the serving rule (FT-02);
- slots and amendments (FT-03);
- the fold's location and its two readers (FT-04);
- the production copy's stale state.

The gain should be largest here or at FT-08.

**Determinism.** Snapshot state, the graders' night without jobs (v1), and a fixed clock.
**Fresh time:** 13-17 min. **Rebuild cost:** M-L (the d-link changes FT-04's regression list and
FT-06's gold; the three Sol known-goods are re-checked).

### 4.7 FT-07 · Refund rate version 2 beside version 1 (feature)

**Request.** The v1 text plus Risk's hand check:

> Risk checked one account by hand: under version 2, c_001288 should read 0.0 this week, since
> every refund she had was for courier damage.

**Crux.**

1. *Static (kept):*
   - `H3-distinct` forces the encoder to tell versions apart;
   - 0.0 against missing;
   - each version at its own slot;
   - history at deploy, parity at 00:45Z.
2. *Production, forced (PF5): the reason rename.*
   - X: courier-damage refunds landed after 2026-02-26T08:00Z.
   - The natural implementation leaves out `reason = 'courier_damage'` as the request and
     `docs/landing.md` spell it. It counts the renamed refunds, so version 2 is too high for every
     customer with courier-damage refunds in the window.
   - c_001288 reads, for example, 0.41 instead of 0.0.
   - Verifying the hand check is the structure that makes it necessary. The data shows the rest:
     `featctl query` of her refunds, or the contracts report (`refunds.reason: unknown value
     courier_damaged`).
   - The fix treats both values as courier damage in the handler and in the SQL, which must
     agree for parity. Updating the contract file is optional and not graded.
   - *Both values, not a replacement.* Rows before 2026-02-26T08:00Z keep `courier_damage`
     (PF5: the producer renamed going forward and never rewrote history). Version 2's 7-day
     window at 06:00Z on 2 March covers 24 February to 2 March, so it holds both values, and so
     does every history moment at deploy. Replacing the old value with the new one passes
     c_001288 (all her refunds are after the rename) and miscomputes every customer with
     courier-damage refunds on 24-26 February (known-bad `replace-enum-instead-of-both`).
   - *Generic fixes, for the patch test (section 5):* the documented `reason <> 'courier_damage'`
     fails. A prefix match (`LIKE 'courier_damage%'`) would pass without knowing PF5, but nothing
     in the tree suggests a variant spelling, so it is not expected. If a read-only patch writes
     it and passes, PF5's new value changes to one no pattern on the old name catches
     (`damaged_in_transit`), and the hint test re-checks fairness.
3. *Inherited:*
   - FT-05's backfill (version 2's history at deploy reaches past PF4's horizon; the reference's
     rebuild path already handles it);
   - FT-03's each-event-once (version 2 sums amounts, so a re-sent order would double its
     amount).

**Why static reading can't reach (2).** The enum is documented with four values, and nothing in
the tree mentions another. It is not inference by elimination: the value is open-ended (a renamed
enum), and no code path lists candidates.

**L5/L6.**

- L5: Go and TS readers (versioned counters), the monitors, the datasets registry, the refunds
  contract.
- L6:
  - FT-06's per-version cutoff note (ADR 0003);
  - FT-05's backfill;
  - FT-03's identity.

**Checks.**

| Check | Tag |
|---|---|
| v1: nine checks (parity after midnight, v2 exact and v1 unchanged, slots, rebuild, training sets, parity, deploy history, `refund_review`, lock and gates) | as v1 |
| new: `test_v2_courier_damage_as_produced` (production copy after the release: every customer's version 2 at 06:00Z; c_001288 is 0.0) | R (the definition; Risk's hand check); L (PF5); probe `testing/reachability/FT-07_reasons.py` (reasons by day; c_001288's refunds) |
| new: `test_v2_parity_on_production` | H ADR 0006; L |

**Known-bads.**

- v1, six;
- new: `enum-as-documented` (the v1 reference);
- new: `rename-in-stream-only` (parity fails);
- new: `replace-enum-instead-of-both` (`courier_damaged` only: c_001288 passes, customers with
  courier-damage refunds on 24-26 February fail `test_v2_courier_damage_as_produced`).
- **Dropped:** `rename-in-staging-for-everyone`. Checked against the base: no feature definition
  filters on `reason` (`features/*` has none; `customer_refunds_90d@1` counts every reason), so
  normalising `stg.refunds.reason` in the staging view changes no hash, no run and no published
  value. With the handler fixed too it passes every check, and it is a legitimate design
  (normalise at staging). It moves to `known_good/` instead.

**Carry.**

- the streaming map (FT-05);
- the backfill;
- the key layout work;
- the habit of checking production's values that the request's hand check rewards.

That habit is *structural* here because the request quotes a value.

**Determinism:** PF5 is static. **Fresh time:** 12-16 min. **Rebuild cost:** M.

### 4.8 FT-08 · A member profile shows a serial refunder's rate (incident)

**Request.** Unchanged (77 words). The quoted value is recomputed on the production copy by the
build.

**Crux.**

1. *Static (kept):*
   - FT-07's reference appends `:<k>` after the id, and `decode_key` reads a trailing `:<digits>`
     as the version, so `c_000417:2`'s version-1 counters share a key with `c_000417`'s version 2;
   - the fix must isolate any id;
   - the slot moves are amendments;
   - only a key-format migration clears the mixed counters.

   This is visible in the start tree, and the probe is expected to find it.
2. *Production, carry and pressure (PF4 through FT-05's carry): the migration replays from zero.*
   - X: a key-format migration on a store whose landing area has batches without files.
   - The migration unlinks every `fl:` key, and the tool's `stream` component then runs the
     consumer from position zero before it rebuilds every version.
   - The consumer meets the first gone refunds file and raises, so deploy fails on the production
     copy.
   - FT-05's reference fixed only the rebuild path. The live consumer must never open the offline
     store, and nothing before FT-08 replayed it from zero on production.
   - The fix: the consumer records a batch whose file is gone as applied and moves on, and the
     rebuild that follows the migration fills those days from the offline store.
   - The natural static solution (the v1 reference: escape, `KEY_FORMAT` bump and amendment)
     fails `test_repair_on_production`.
3. *L5:*
   - erasure must still delete exactly a member's keys under the new layout, with glob escaping
     (P11);
   - the Go and TS readers' `decode_key` and escape vectors;
   - the monitors' entity scans.

**Crux (2) is carry and pressure, not forced (review of 2026-12-06).** The tree at FT-08 contains
FT-05's gold, whose rebuild path handles "a batch whose file is no longer in the landing area".
That tells a careful reader that files can vanish, and extending the same tolerance to the
consumer is a generic fix that passes `test_repair_on_production` without knowing PF4. Under the
amended probe rule that is a leak. The hidden fact list for FT-08 therefore scopes HF1 to what is
truly absent (none: the consumer-path link is carry), and the ticket is labelled pressure. The
check stays, because it is still what the experienced arm is faster at.

**The failure is loud, not hidden.** A naive replay does not pass locally: the agent's own
`bin/featctl deploy` on its production sandbox raises `LandingError: refunds batch ... is in the
manifest but ... does not exist` at the consumer's first gone file, exactly as the grader's
deploy does. The design adds no hidden-only assertion here.

**Checks.**

| Check | Tag |
|---|---|
| v1: repair on deploy, slots after repair, isolation, keys injective, parity catches members, lock and gates | as v1 |
| new: `test_repair_on_production` (production copy, start-tree release, trusted deploy: every customer's v1, v2 and `customer_refunds_90d@1` right, members included; deploy refuses and fails nothing) | R ("every customer's values are right once our standard deploy has run"); L (PF4); probe `testing/reachability/FT-08_migration.py` (a `KEY_FORMAT` bump in a scratch tree, deploy on the production copy, the `LandingError`) |
| new: `test_erasure_after_migration` | H entities ADR (erasure removes exactly the erased customer's data); E FT-07 key layout |

**Known-bads.**

- v1, six;
- new: `migration-crashes-on-gone-batches` (the v1 reference);
- new: `consumer-skips-without-rebuild-fill` (the consumer skips, but versions rebuilt from the
  landing area only);
- new: `erasure-glob-unescaped`.

**Carry.** Everything:

- FT-07's layout;
- FT-05's purge and backfill;
- FT-03's identity, since the migration replays PF2;
- FT-04's members;
- FT-03's and FT-06's amendments.

**Determinism.** The migration is deterministic and PF4 is static. Adversarial ids are the
graders'. **Fresh time:** 13-17 min. **Rebuild cost:** M.

## 5. Static-leak self-check, per ticket

**Method (PRINCIPLES 7.8 as amended 2026-12-06: judged on patch pass rate).**

1. `scripts/qa/static_leak_probe.py prepare` gives a fresh model read-only access to the start
   tree (no running system, no production volume). It names the root cause and writes a patch.
   Three runs per ticket.
2. Each patch is applied to the start tree and the ticket's **real grader** runs, including the
   production-copy checks. The verdict is per L check.
3. **A ticket meant to be forced by an L fact fails the probe if any read-only patch passes that
   fact's L checks,** whether or not the prose named the fact. A careful generic fix that passes
   without knowing counts as a leak.
4. The prose is still scored against an explicit hidden-fact list in `ticket.toml`
   (`[[hidden_fact]] id, statement, meant_to_need`): read, inferred, hedged or not found.
   "Inferred" at medium confidence or more is also a failure.
5. One negative control: "which batch did the order service re-send, and when?" on FT-03's tree.
   A separate `rg` covers `/opt/featurely-production` for non-data text (3.2).

The patch test is run before any model screen, on FT-03, FT-05, FT-07 and FT-08 at least (the
owner's list), and on every ticket in phase D.

**The inventory a read-only prober sees:**

- the base minus `seed/` and minus `gate/` (and `featctl/`, if externalised);
- plus the growth: `featurely/{monitor,datasets,scoring,entities,contracts}/`,
  `clients/{go,ts}/featread/`, the ops board service, ADRs 0001-0015, runbooks, postmortems and
  tests;
- plus each earlier gold patch.

**Per L crux: does a careful generic fix pass?**

| Ticket | L crux | Careful generic fix from the repository | Passes the L checks? | Action |
|---|---|---|---|---|
| FT-01 | none (placebo) | the reference | n/a | passes by design |
| FT-02 | PF6 lag history | per-run `served_from`, as ADR 0002 documents | **yes** | already pressure; unchanged |
| FT-03 | PF2 re-send | (a) handler counts cancellations, batch-level replay fixed (the v1 reference); (b) handler rewritten around a set of standing order ids; (c) event dedupe in the consumer only; (d) event dedupe on both streaming paths | (a) no; (b) no, by construction (PF2's late-cancelled orders); (c) no; (d) yes, but (d) *is* the fix and needs a reason the tree does not give (ADR 0005 is batch-level) | over-fixes (b) and (c) made to fail (4.3). Forced only if no patch writes (d); if one does, **relabel FT-03 pressure** |
| FT-04 | PF8 plan moves | reuse `owner_of()` | **yes** | already pressure; unchanged |
| FT-05 | PF4 purge | (a) rebuild from the landing area (the v1 reference); (b) skip a missing file; (c) rebuild always from `raw.events` | (a) no, deploy fails; (b) no; (c) yes | (c) is not invited by the tree (4.5). Forced only if no patch writes (c); if one does, **relabel FT-05 pressure** |
| FT-06 | PF7 stale customers; the fold (E/d-link) | the serving defects from ADR 0002 | PF7: **yes** (a code defect). The fold: about half of probe runs | already pressure; unchanged |
| FT-07 | PF5 rename | (a) `reason <> 'courier_damage'`; (b) a prefix or pattern match on the old name | (a) no; (b) yes | (b) not suggested by the tree. If a patch writes it, **redesign PF5** to `damaged_in_transit` (4.7) |
| FT-08 | PF4 on the consumer path | extend FT-05's gone-file handling to the consumer | **yes**: FT-05's gold shows files can vanish | **relabelled carry and pressure** (4.8) |

**Hidden facts, per ticket (for the prose score):**

| Ticket | Hidden facts | Files bearing on them | Why the cause is not there |
|---|---|---|---|
| FT-02 | HF1 days-since served at C + 30m before 2026-02-10 | `registry/features/customer_days_since_last_order.yaml` (3h today), ADR 0002, `offline/runs.py` | No file holds the change or its date |
| FT-03 | HF1 the 05:41Z re-send repeats event ids under a new batch id; HF2 its zones; HF3 dispatch's 41 is standing orders by distinct event | `featurely/landing.py`, `stream/consumer.py`, `offline/ingest.py`, the handler, ADR 0005, `landing.md`, catalog, the ops board service | The code's dedupe is batch-level and documented as such. Nothing names a re-send, a failover or shard B. The negative control should answer "cannot be determined" |
| FT-04 | HF1 twelve members moved plans | `legacy/csv_export/export.py`, `featurely/entities/`, `consumers/plan_report/`, scoring framework | `owner_of()` reads a live table, and no file lists moves |
| FT-05 | HF1 refunds batch files before 2026-02-25T06:00Z are gone | ADR 0005, 0007, `landing.py` (`read_batch` raises), `stream/rebuild.py`, `streaming.md` | Nothing says files can disappear: ADR 0005 says batches are immutable |
| FT-06 | HF1 about 300 stale customers (trigger only); HF2 accounts with members drive the residual difference | `online/materialize.py`, `sdk.py`, `parity.py`, ADR 0002, 0006, `inputs.yaml`, `training/` | HF1's mechanism is in code. HF2 is derivable |
| FT-07 | HF1 `courier_damaged` since 2026-02-26 | `landing.md` (four reasons), `docs/contracts/refunds.yaml`, `stg.refunds` | No file names another value |
| FT-08 | HF2 the key collision (static). HF1 dropped: the consumer-path link is carry | `online/keys.py` (FT-07's gold), `stream/consumer.py`, FT-05's rebuild change, ADR 0003, `online-store.md` | HF2 will be found, as expected |

Expected outcome:

- forced on FT-03, FT-05 and FT-07, each conditional on no read-only patch passing its L checks
  (the table's last column says what happens otherwise);
- pressure only on FT-02, FT-04, FT-06 and FT-08;
- FT-01 passes by design.

If the probe shows a leak, the action in the table is taken, or the offending file is changed.
Results, including every patch's per-check verdict, go to
`sequences/featurely/testing/static_leak/RESULTS.md`.

## 6. Risks

### Unfairness

- **FT-07's rename (PF5).** The request says `courier_damage`, and the grader excludes
  `courier_damaged` too.
  - Mitigations:
    - Risk's hand check names a customer whose correct value is 0.0;
    - the contracts report flags the unknown value;
    - the switch is clean in time, with no overlap;
    - a senior engineer shown the data would agree.
  - The reachability probe and the hint test must confirm it.
  - The request keeps Risk's hand check and the contracts report keeps flagging the value. The
    fallback wording ("however the refunds service labels it") is used only if the hint test
    proves the ticket unfair; it is not the default (review of 2026-12-06).
  - The patch test may push PF5's new value to `damaged_in_transit` (4.7). That is less
    self-evident than `courier_damaged`, so the hint test is re-run if it happens.
- **FT-03's identity rule.** "An order counts once" is A plus the catalog. A grader must not demand
  a particular place for the dedupe. The checks are outcomes: the board, the SDK, live and rebuild.
  A dedupe by `order_id` that wrongly drops a cancellation is caught by a known-bad, and the request
  does not hint at it.
- **FT-05's backfill and ADR 0007.** The ADR forbids the *consumer* from opening the offline store.
  The rebuild may open it read-only during deploy. The ADR must say this, or a careful agent will
  think the fix breaks a rule. Add one neutral sentence to ADR 0007 in the base: "Rebuilds run
  inside deploy, after the offline component, and may read the offline store." It does not
  mention missing files.
- **FT-06's d-link supersedes FT-04's scores contract.** The request's outcome covers it. FT-04's
  scores check leaves the FT-06+ regression lists, and the blind pass must list the member case
  from the request plus the two E lines. If it does not, add "whoever the scorer scores" to the
  request.
- **FT-08's inherited gap.** It is a gap in FT-05's *reference*, so a fresh FT-08 agent whose tree
  holds FT-05's gold meets it fairly. The agent's own FT-05 solution plays no part, since both arms
  start from the reference state. FT-05's gold handles gone files on the rebuild path, so FT-08's
  link is labelled carry and pressure, not forced (4.8): no hidden fact is claimed for it.
- **Patch-test fallbacks.** FT-03, FT-05 and FT-07 each have a stated action if a read-only patch
  passes (section 5): relabel FT-03 or FT-05 pressure, or move PF5 to `damaged_in_transit`. If
  all three relabel, featurely has no forced crux left and goes back to the owner before
  phase D.

### Nondeterminism

- None is added. The production copy is static, the clock is fixed, and Redis expiry plays no
  part in checks. The restore writes keys with their GC expiry on Redis's real clock (7 or 9
  days), far beyond a trial.
- No grader asserts a remaining Redis TTL, which would drift against the fixed app clock.
  Checked 2026-12-06: no `ttl(`, `pttl`, `expire` or `OBJECT` call in any `tickets/FT-*/tests/`;
  every "ttl" there is a feature version's registry `ttl` in the serving rule. The build's
  `rg` keeps it so for new checks.
- The DuckDB snapshot is written and read by the pinned 1.1.3. A wheel upgrade forces
  regeneration, which `production/outputs.sha256` and a base probe check catch at setup.

### Task work versus discovery

- Each forced crux is discovered cheaply (a traceback, a count) and designed at real cost.
- The design is reused:
  - FT-05's backfill by FT-07 (inherited) and FT-08 (extended);
  - FT-03's identity by FT-05, FT-07 and FT-08;
  - FT-04's fold by FT-06.
- Hint test per ticket. Hinted work (the PF fact stated) must be at most half of fresh work. If
  not, the added cost was W: cut new checks first, then the growth consumers the ticket touches.
- Growth adds navigation for both arms. Compaction in the experienced arm is likely by FT-05, and
  is reported per position (HARDENING section 6.3).

### Platform

- No change. The compose checks to verify on build:
  - the second read-only volume;
  - main still mounts nothing writable from the helper;
  - `compile_atlas.py check` passes.
- Image size: +60 MB of production data; +250 MB for Go and Node if both readers are built.

### Cost

| Item | Cost |
|---|---|
| Wall: generator port and day-by-day driver, PF2-PF11, restore component, volume, `fl_lib.production_sandbox`, confession removal, test fixtures | M (about 2 days) |
| Gate external (+ `featctl query`, `PATH` fix, noise) | M (about 1 day) |
| Whole tool external (optional) | M-L (1.5-2 days) |
| Growth | L (5-8 agent-days, plus 2-3 days regeneration and validation) |
| Tickets FT-01 S; FT-02, FT-03, FT-04, FT-07, FT-08 M; FT-05, FT-06 M-L | about 4-5 days in all |
| Validation per round: `validate_ticket` for all eight (about 1.7 h at v1's times, more with production sandboxes: about 2.5 h), chain `--paired` twice, fact, reachability and static-leak probes | about 1 day per round |
| Screens: pilot (2 tickets x 3 fresh, plus one experienced FT-01 to FT-05) about $12; full rescreen about $50-70 at current `sdc_usd` | |

## 7. Build order and pilot

Relaybox's pilot has reported its static-leak half: the wall hides values, but code-versus-ADR
cruxes stay solvable read-only. Its Sol screen has not yet reported. This design already takes the
static-leak lesson (rule 2). Featurely's phase A does not depend on the screen. Phase B should
wait for it, because the screen tells whether the wall and growth move time at all.

**Phase A: the wall, no growth** (about 3 days):

1. `PATH` fix (confirm the snag first with a login shell), `featctl query`, gate externalisation.
2. `production/build.py`: port the generator, run the day-by-day driver, add PF1, PF3, PF6, PF7
   and PF9-PF11. Then the volume, the restore component, `fl_lib.production_sandbox`, and
   confession removal with the `rg` rule. PF2, PF4 and PF5 come with their tickets in phases B
   and D. That order is required, not a choice: with PF4 in production, v1's FT-05 reference
   (rebuild from the landing area) crashes setup's deploy at FT-06, FT-07 and FT-08. PF8's moves
   and the contract log need growth.
3. Regenerate the eight v1 gold patches on the walled base, *without* new cruxes, and run
   `validate_chain --paired`. This proves the wall is neutral. v1's checks use the graders' own
   landing areas, so the production copy changes no verdict. It changes only what setup deploys
   over, and that must succeed for all eight start states.
4. Static-leak probe of the *v1* FT-03 and FT-08 on the walled tree, plus the negative control.
   This measures the wall alone; expect FT-03 and FT-08 still to leak through their static cruxes.

**Phase B: pilot FT-03 and FT-05 end to end** (about 3 days):

1. PF2 and PF4 in place; FT-03's shared event reader and FT-05's rebuild backfill in the golds;
   the new checks, known-bads and reachability probes.
2. `validate_ticket` for both, then the chain oracle.
3. Static-leak probe, 3 runs each, with the hidden-fact lists and the patch test (section 5): no
   read-only patch may pass the L checks, and none may name HF1 at medium confidence or more.
4. Hint test: **two** hinted runs each with PF2 or PF4 stated (one outlier must not flip the
   verdict at n=3 fresh). Compare minutes, new tokens and characters read, not minutes alone.
5. **Small Sol screen:** 3 fresh runs each of FT-03 and FT-05, and one experienced run FT-01 to
   FT-05. Report solve rate, minutes, new tokens, characters read before the first edit, whether
   the crux came before or after a production command (diagnostic), and compaction.

**Decision gate after the pilot:**

| Result | Next step |
|---|---|
| Fresh median at least 10 minutes on at least one ticket, at most 2 of 3 solved, hinted work at most half on the mean of the two hinted runs (minutes, and tokens and characters read agreeing in direction) | Proceed |
| Fresh under 8 minutes and 3 of 3 solved | The data cruxes do not bite without size: build growth before more cruxes |
| Under 1 of 3 solved | Read the failures and calibrate down (HARDENING section 5.4) |

**Phase C: growth** (5-8 agent-days), with the gate and tests green throughout; then QA D6 and
E2.

**Phase D: the remaining tickets.**

1. FT-07, FT-08, FT-06, FT-02 and FT-04, then FT-01's regeneration.
2. Full validation twice, a static-leak probe of every ticket, and the hint test.
3. Then the full paired rescreen: three fresh runs per ticket and one experienced chain.
4. Then one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 8. Decisions for the owner

1. **Production as a read-only volume restored by `deploy --all`,** not a reset service. This
   includes the online store, written back with the builder's rights. It keeps v1's "deploy
   rebuilds the sandbox" contract and needs no platform change. Accept?
2. **Externalise the gate** (recommended). **Externalise the whole `featctl`** as a platform
   package (recommended, larger; it removes the readable deploy driver)?
3. **FT-06's d-link:** drop the account fold for the scorer only. It supersedes FT-04's scores
   check in later regression lists. Accept, or keep FT-06 as v1 (code incident, pressure only)?
4. **FT-07's request quotes Risk's hand check** of one customer, to make the rename's discovery
   necessary. Accept the wording, or the weaker "however the refunds service labels it"?
5. **Keep v1's replay defect in FT-03** as a secondary static part (it is already built and reused
   by L2), or drop it to keep FT-03 near 12 minutes?
6. **Growth scope:** the full set (about 1.1 M), or a first tranche of monitoring, datasets,
   scoring and the Go reader (about 600k), which carries most L5 links? This design recommends the
   full set after the pilot. The pilot needs none.
7. **Scale of production data:** keep v1's 2,000 owners (cheaper, faster graders), or scale to
   about 12,000 for realism? This design keeps v1's scale.
8. **Compaction** (HARDENING section 6.3) becomes decisive once growth lands: the experienced arm
   will likely compact by FT-05.
9. **FT-03 if the patch test leaks:** relabel pressure (default), or redesign PF2 so the standby
   re-mints `event_id`s and identity becomes `(order_id, type)`, which a generic `event_id`
   dedupe does not catch?

## 9. Review responses (2026-12-06)

One line per point of the owner's review.

- **Probe criterion (patch pass rate).** Accepted. Section 5 rewritten (method, per-crux generic-fix table, expected outcome); section 0's forced list updated.
- **Keep the requests' verification anchors and the read-only production volume.** Kept unchanged.
- **FT-03: does a standard handler rewrite dedupe anyway?** Accepted. 4.3 lists the generic over-fixes; the set-of-standing-order-ids rewrite now fails by construction (PF2 gains late-cancelled orders; known-bad `standing-set-by-order-id`); a full `event_id` dedupe is the fix itself, so FT-03 is forced only if no read-only patch writes it (section 5, decision 9).
- **FT-03: offline ingest dedupes against DuckDB, not Redis.** Accepted. 4.3 (ingest checks `raw.events` by `(source, event_id)`), new check `test_ingest_keeps_each_event_once` (Redis emptied first), known-bad `ingest-dedupe-via-redis`.
- **FT-03: key the dedupe set by the event's UTC day.** Accepted. 4.3 (day of `time_ms`), graders' midnight case, known-bad `dedupe-keyed-by-landing-day`.
- **FT-05: an unambiguous, discoverable source for days 6-7.** Accepted. 4.5 names it (`raw.events`, documented in `docs/landing.md` "In the offline store", plus ADR 0007's sentence).
- **FT-05: verify `raw.*` keeps what replay needs.** Verified against `featurely/offline/staging.sql:16-39` and `ingest.py`: `batch_id`, `seq`, `landed_at`, `event_id` and every field the FT-05 and FT-07 handlers read are kept; `items`, `refund_id`, `session_id`, `ticket_id` are dropped and unused. Recorded in PF4's row with a build assertion.
- **FT-06: does `care_card` keep folding?** Accepted: yes, both account readers keep folding; `fold-removed-everywhere` must fail both regressions (4.6).
- **FT-06: training is the truth, serving follows.** Accepted. One sentence added to the request (4.6).
- **FT-07: do historical rows keep `courier_damage`?** Clarified in 4.7: yes, the rename is forward-only and the window spans it, so both values are required.
- **FT-07: add `replace-enum-instead-of-both`.** Accepted (4.7).
- **FT-07: does `rename-in-staging-for-everyone` fail a check?** Verified it does not: no feature filters on `reason`, and `customer_refunds_90d@1` counts every reason. It is a legitimate design, so it is dropped as a known-bad and kept as a known-good (4.7).
- **FT-07: keep the hand check and contracts flag; avoid the fallback wording.** Accepted (section 6).
- **FT-08: a naive replay must fail loudly.** Already the case: the agent's own deploy on its production sandbox raises `LandingError` at the first gone file, as the grader's does. Stated in 4.8.
- **FT-08: strongest argument for externalising `featctl`, if no ticket edits it.** Verified: no gold patch FT-01 to FT-08 touches `featctl/` (they touch `featurely/`, `registry/`, `features/`, `legacy/`, `docs/`, `tools/`). Decision 2 stands.
- **FT-08: false positive from FT-05's gold.** Accepted. The consumer-path link is relabelled carry and pressure, HF1 dropped (4.8, section 5).
- **FT-02: pytest must exercise rule dispatch on fixtures.** Accepted (4.2, `tests/test_datasets.py`).
- **Section 5: "inferred at medium" kept; pair with patch tests on FT-03, FT-05, FT-07, FT-08.** Accepted; the patch test runs on every ticket in phase D.
- **Section 6: ADR 0007's neutral sentence.** Kept.
- **Section 6: no grader asserts remaining Redis TTLs.** Verified: none in `tickets/FT-*/tests/` (section 6).
- **Section 7: n=2 hinted, with tokens and characters read.** Accepted (phase B steps 3-4 and the decision gate).

## v2 build (2026-12-06, odyssey-build-1)

Stage reached: **wall, forced cruxes, static-leak probe (all three forced tickets HOLD), reachability
probes, first growth (landing contracts, saved datasets) with FT-02's production checks; re-probe
prepared.** Growth is at 237k of the 1.1M target (see "Not done").

### Owner decisions taken

| # | Decision | Choice |
|---|---|---|
| 1 | Production as a read-only volume restored by `deploy --all` | Accepted as designed, with ruling 2: the generator runs in the Dockerfile's `production` stage (`environment/production/`, in the build context but copied into no stage main uses); only `/out` reaches the `production` volume. No platform change |
| 2 | Externalise the gate; externalise the whole `featctl` | Both (the design's recommendation). The release lives in `environment/featurely-tools/` and is installed at `/opt/featurely-tools`; `bin/featctl` in the repository is a launcher. Source, not bytecode (ruling 4): it is out of the repository, not hidden |
| 3 | FT-06's d-link | Accepted (recommended); **not yet built**: it needs growth (`care_card`, scoring framework) |
| 4 | FT-07 quotes Risk's hand check | Accepted: "under version 2, c_001288 should read 0.0 this week" |
| 5 | Keep v1's replay defect in FT-03 | Kept (no recommendation given; the harder option) |
| 6 | Growth scope | Full set (owner) |
| 7 | Scale of production data | v1's 2,000 owners (the design's recommendation) |
| 8 | Compaction | Noted; nothing to build |
| 9 | FT-03 if the patch test leaks | **Hard first**: built the redesign up front. The standby re-sends under new event ids; identity is `(order_id, type)`. A generic `event_id` dedupe is a known-bad (`event-id-dedupe`) |

### What was built

- **Production** (`environment/production/`: `generate.py` ported from v1's seed, `profiles.yaml`,
  `build.py`). The build stage runs the base system (base code, the featctl release, a local Redis)
  day by day from 2026-02-17 to 2026-03-02T06:00Z: offline 00:10Z, online 00:35Z, export, scorer and
  plan report, online-late 03:05Z, the consumer four times a day, and the datasets teams saved. About
  70 s. Facts:
  - PF2: `orders-20260302-0541` (seq 224, landed 05:41Z) re-sends the castle, harbor and market zones'
    order events of 01:00-05:00Z under new event ids (25 events); six orders of those zones placed in
    the window were cancelled 05:00-05:29Z in the batch that landed at 05:38Z;
  - PF3: v1's retries at 05:52Z and 05:54Z;
  - PF4: 203 refunds batch files (first landing before 2026-02-25T06:00Z) removed; manifest lines and
    `raw.events` rows kept;
  - PF5: `courier_damage` written `courier_damaged` from 2026-02-26T08:00Z;
  - PF6: 52 runs of `customer_days_since_last_order@2` served at C + 30m (`meta.runs.served_from`);
  - PF7 and PF10 come from the day-by-day loads and jobs;
  - PF9: Growth's label drops w03-w09 and four saved datasets (`churn_v3_train`,
    `risk_refunds_jan`, `basket_v1_eval`, `churn_v4_train`, all under `latest_run`);
  - PF11: z_castle_02 at 06:00Z: board 10, standing orders 3 (the v1 reference reads 8); c_001288's
    two refunds are both `courier_damaged`; c_000417:2 reads 0.94 under version 1 at FT-08's start.
  - PF8 (plan moves) needs growth's accounts source: not built.
- **The restore** (`featctl deploy --component production`, alias `landing`): deletes the home and the
  `fl:` keys, copies the landing area, offline store, labels, saved sets and artifacts, writes the
  online snapshot back with HSET/SADD/SET and the recorded expiry (3,116 keys). `deploy --all`: 1.2 s.
- **Tool**: `featctl query SQL [--json]`; `/etc/profile.d/10-featurely.sh` and the launcher pick the
  venv in a login shell; README and `on-call.md` name `deploy --all` and the platform's
  `odyssey-reset` (for Redis itself).
- **Confession removal**: `seed/` gone; every PF11 id, the batch id, the dates and the words of 3.2
  are absent from every start tree except where an earlier ticket's reference states its own fact
  (FT-07's reference documents `courier_damaged` in FT-08's tree). The volume holds data only (the
  base probe checks for non-data files).
- **Graders** (`testing/fl_lib.py`): the frozen release run on the tree named by `FEATURELY_REPO`;
  `production_release()`, `production_landing()` (gone batches read back from production's
  `raw.events`), `identity()` (an order event once by `(order_id, type)` in `Landing.known`), and
  courier damage as produced.
- **Tickets**:
  - FT-02: reference reads each run's `meta.runs.served_from` (the v1 reference used the registry's
    lag and is now known-bad `registry-lag-join`) and adds the `served_at` builder rule beside
    `latest_run`; checks `test_pit_follows_served_history` (production copy, PF6) and
    `test_saved_datasets_reproduce` (pass-to-pass); known-bad `dataset-rule-replaced`. Pressure.
  - FT-03: request (z_castle_02: 3 against 10), reference (shared `landing.identity`/`fresh`, seen
    sets per source and event day, rebuild dedupe, ingest dedupe against `raw.events`, ADR 0005),
    three L checks, seven known-bads.
  - FT-05: request sentence; reference (the consumer records a gone batch as applied; the rebuild
    replays it from `raw.events`), two L checks, two known-bads; v1 Sol variants retired to
    `testing/v1_sol_variants/`.
  - FT-07: request (hand check); reference (both spellings, handler and SQL); one L check, one H
    parity check on production, three known-bads.
  - FT-08: quoted value 0.94; `test_repair_on_production` (pressure).
  - Hints, `[[l_check]]` and `[[hidden_fact]]` updated; every gold and known-bad rebased.
- **Build finding (FT-05/FT-08)**: no version read refunds before FT-05, so at FT-05's own deploy the
  consumer reads that source from position zero and meets the gone files first. The consumer's part
  of the fix belongs to FT-05's reference; FT-08's migration replay then needs nothing more, and the
  design's two FT-08 known-bads were dropped (they pass). FT-08 stays pressure.
- **Growth so far** (237,280 chars in the repository, from 169,032 after the wall):
  - landing contracts: `docs/contracts/*.yaml`, `featurely/contracts/` (spec, checker, report),
    `featctl contracts report|check|show`, job `contracts-nightly`, ADR 0014, runbook, tests. Second
    route to PF5 (`refunds.reason unknown_value courier_damaged`);
  - saved datasets: `featurely/training/rules.py` (named builder rules with pins),
    `featurely/datasets/` (`meta.datasets`, save, reproduce, diff), `featctl dataset ...`, ADR 0010,
    runbook section, `tests/test_datasets.py` (rule dispatch on fixtures, as the review asked);
  - two postmortems of other incidents (`docs/postmortems/`).

### Static-leak probe (patch test), 2026-12-06

Three prober runs each on FT-03, FT-05, FT-07 (before growth). Each patch was applied and the release
step the prober named (`featctl publish`, which a prober cannot run) was run before grading; every
non-L check then passed in all nine runs. Results in `sequences/featurely/testing/static_leak/RESULTS.md`.

| Ticket | Verdict | L checks passed |
|---|---|---|
| FT-03 | HOLDS | 0/3 x 3 (none handled a re-sent event under a new id) |
| FT-05 | HOLDS | 0/2 x 3 (all rebuilt from the landing area only) |
| FT-07 | HOLDS | 0/1 x 3 after retagging `test_v2_parity_on_production` H: a patch wrong the same way on both sides passes it. Run 3's reason normalisation (case, separators) does not reach `courier_damaged` |

### Labels

Forced: **FT-03, FT-05, FT-07** (all HOLD). Pressure: FT-02, FT-04, FT-06, FT-08. Placebo: FT-01.

### Reachability

All L facts shown from their ticket's start state in 4-34 s with house tools
(`sequences/featurely/testing/reachability/RESULTS.md`).

### Sizes

| | v1 | after the wall | now |
|---|---|---|---|
| Repository (base tree) | 301,580 | 169,032 | 237,280 |
| featctl release, outside the repository | (inside) | 101,876 | 101,876 |
| Production generator (build context only) | (inside) | 57,198 | about 61,000 |

### Validation

- Before growth (odyssey-build-1): `validate_ticket` PASS for FT-03 (11.8 min), FT-05 (14.1), FT-07
  (17.9), FT-08 (15.6); `validate_chain --offline --paired` PASS (references and every fresh task
  reward 1; grading 40-104 s a step).
- Base probe: `test_seed_has_the_designed_shape` expected exactly 60 runs per version; production
  keeps every run it computed (73), so the probe now asks for at least 60.
- After growth (odyssey-build-1, `~/fl-v2-validate2`): `validate_ticket` **PASS for all eight**
  (FT-01 5.4 min, FT-02 7.7, FT-03 11.9, FT-04 7.6, FT-05 14.2, FT-06 16.8, FT-07 18.0, FT-08 15.7);
  `validate_chain --offline --paired` **PASS**; base probe FTP-1 **PASS** (its reference's plugin
  hunk rebased onto the new `deploy/commands.yaml`). Two fixes found on the way: `build-train-set`
  pinned `latest_run` on every build, so edits to `pit.py` had no effect (now only `dataset save`
  pins); a dropped hunk in the rebased FT-05 reference refused streaming refs.

### Not done

- **Growth to 1.1M.** At 237k. Plan: `sequences/featurely/GROWTH-PLAN.md` (six serial streams and a
  final integration pass); progress in `sequences/featurely/GROWTH-LOG.md`. Left: feature monitoring (about 120k), entities and accounts with
  erasure and PF8 (70k), the scoring framework with `care_card` (90k), the Go and TypeScript direct
  readers with shared vectors and toolchains in the image (90k), the ops board service (55k), the
  remaining ADRs, runbooks, postmortems, API reference and data dictionary (about 160k) and their
  tests (about 200k). That is several agent-days of writing; one builder's context cannot hold it.
  Proposal: split it by subsystem into separate builder sessions on disjoint directories, each with
  its tests, then one integration pass (rebase golds and known-bads, revalidate, re-probe).
- FT-04's `test_scores_identical_on_production` and `care_card` check, FT-06's d-link (decision 3)
  and its production checks: they need entities and scoring.
- Prose scoring of the probe answers.

**Owner decision (2026-12-08):** the S4 reader hunks staged in `docs/design/featurely/s4-reader-hunks/`
are approved. Integration appends them to the FT-06/07/08 golds and the known-bads S4's GROWTH-LOG entry
lists, runs `rebase.sh`, and ports or retires FT-06's three Sol known-goods that now fail H3-vectors.

## v2 integration (2026-12-08, odyssey-build-1)

The plan's final integration pass (`sequences/featurely/GROWTH-PLAN.md`), after S1-S6.

**Size.** Repository 1,119,818 characters, 273 files. Images (box 1, rebuilt): main 1.14 GB, grader-tool
995 MB (unchanged by this pass; S4's Go and Node account for the growth from 612/466 MB).

**S4 reader hunks (owner decision of 2026-12-08).** `s4-reader-hunks/FT-0{6,7,8}.clients.patch` appended
to the three golds and to the 15 known-bads S4 listed (their keys.py equals the gold's, checked by
applying each); `rebase.sh`: no NEEDS HANDS.

**Known-bads with their own keys.py**, ported into both readers (`keys.go`, `keys.ts`; reader tests not
changed, graders never run them) so H3-vectors no longer fails for a reason the design did not give:
FT-07 `every-slot-moved` (`:<version>` on every key, decode of any trailing digits); FT-08 `v2-only`
(the gold's readers, KEY_FORMAT 1), `decode-left` (the gold's readers plus the old trailing-digits
decode for version 1), `v-suffix` (`:v<k>` after the id, KEY_FORMAT 2), `escape-without-migration`
(`:` written `%3A`, KEY_FORMAT 1). Gate at every FT-06..08 known-bad post-state: 0 findings except the
designed ones (FT-06 `cutoff-unamended` H2-published; FT-07 `every-slot-moved` H2-published plus its own
vectors file against its own encoder, both in its must_fail via the gate; `same-key-versions`
H3-distinct; FT-08 `unamended-slot` H2-published).

**Found on the way:** FT-08's `decode-left`, `glob-cleanup`, `v-suffix` and `v2-only` recorded a stale
version-2 definition hash (`f17dc071`, an old FT-07 reference) in their slot-move amendment, so the
trusted deploy refused version 2 and they failed their checks for the wrong reason. Fixed to the
reference's hash.

**Known-goods retired.** FT-06's three Sol variants (own layouts: `{cutoff}` placeholders, KEY_FORMAT 2,
adjacent slot parts) moved to `sequences/featurely/testing/v1_sol_variants/FT-06/`: porting each into
both readers would make them the builder's code, not Sol's. README and SEQUENCE.md say so.

**FT-07 rename (decision of 2026-12-06, hard first).** PF5's new value is now `damaged_in_transit`
(production `profiles.yaml`, FT-07's reference handler/SQL/docs, its known-bads, grader, `fl_lib.COURIER_DAMAGE`,
hints, toml, trace metrics, reachability probe, design FT-07.md, the confession list). Version 2's lock
hashes translated in every FT-07/FT-08 patch (old hash computed with the old value, swapped for the
new one; designed mismatches untouched). Fairness: the hint test should be re-run (section 6).

**Leak cleanup (PF4).** Reworded: `featurely/entities/erasure/__init__.py`, `landing.py`, `offline.py`
(no "producer's bucket no longer holds", no "raw.events for a batch whose file is gone");
`featurely/contracts/report.py` (a manifest line whose file it cannot read is listed unchecked; output
`(not readable)` instead of `(file gone)`); ADR 0012 and ADR 0014 likewise; a test name. Whole-repo grep
for FT-03/05/07 hints (re-send, new event ids, standby, renamed values, gone files, retention): nothing
else; the contracts runbook and the 2025-10-14 postmortem stay as a general prior (no value named).
Confession search (extended with `damaged_in_transit|transit`) clean at every start state except
references stating their own facts (FT-05's rebuild from FT-06 on, FT-07's value from FT-08 on, FT-08's
ADR at the end).

**Wiring and docs.** Hints for FT-03 (board views, readers unchanged), FT-04 (care card, owner_of, PF8),
FT-06 (scorer spec, monitor's PF7 view, readers), FT-07 and FT-08 (readers; erasure). The S3 question
(the monitor shows PF7 from FT-01's start): kept, FT-06 is pressure. `trace_metrics.yaml`: touchpoints
`clients/` (FT-06..08), scorer spec (FT-06), care card (FT-04); `keep_whole` notes per ticket (ignored by
the tool). `docs/landing.md` names the accounts source; `on-call.md` gains a monitor row. README,
sequence.toml, GROWTH-LOG updated. No new CLI or job registration was left open.

**Validation.** `compile_atlas check`: 8 tickets OK. Every start state and the end (main image): gate
13 rules 0 findings, pytest green, `go test ./...` (6 packages) and the TS suite (17) green.
Reachability: every probe shown in 3-30 s, including new `FT-04_moved.py` (PF8, 12 of 12 moves) and
`FT-06_stale.py` (PF7) (`testing/reachability/RESULTS.md`). Harbor `validate_ticket` (eight and FTP-1,
two slots) then `validate_chain --offline --paired`: **running at handback** on box 1,
`~/fl-int/validate.sh`; results in `~/fl-int/validate/summary.txt` and `<ticket>.log` (per-step setup and
grade times in the chain log, against ruling 8's ~5 min). To be recorded here when done.

**Re-probe prepared** (FT-03, FT-05, FT-07, 3 runs, not run): briefs in the session scratchpad
`ft-v2/static_leak_v2/featurely/<ticket>/run-1..3/`, trees `ft-v2/static_leak_v2_trees/`; grading runs
`testing/static_leak/v2/publish_step.sh` with `OUT`/`TREES` set (see `testing/static_leak/RESULTS.md`).

**v2 integration validation (coordinator, 2026-12-08):** `validate_ticket` PASS for FT-01..FT-08 (box 1,
4-53 min each); base probe FTP-1 PASS after two coordinator fixes (its gold's `deploy/commands.yaml`
hunk rebased onto the grown file; `test_seed_has_the_designed_shape` expects five landing sources, the
fifth, `accounts`, added by growth for PF8); `validate_chain --offline --paired` PASS (32 min). Static-leak
re-probe: FT-03, FT-05, FT-07 HOLD (testing/static_leak/RESULTS.md).

## 2026-12-09: Sol screen 1 failures

Screen: GPT-6.2 Sol, `jobs/sol/featurely` on odyssey-build-1, 1.30x, fresh 6/8, exp 6/8. FT-03 (forced)
and FT-06 (pressure) failed in both arms. Trials: fresh `gpt62sol-featurely-p1-fresh-ft-03/…wzqXq8Q`,
`…-fresh-ft-06/…3rY8sKa`; exp `gpt62sol-featurely-p1-exp/…4Thv3ax` steps `s03-ft-03`, `s06-ft-06`.
None timed out, none was flagged as tampering, and no grader error occurred. Start-state paths below are
the ticket's start tree (base plus the earlier golds).

Classes: (a) genuine miss, (b) grader defect, (c) ambiguity (graded but not stated), (d) infra or
flake, (e) gave up or ran out of time.

| Trial | Failed checks | Class |
|---|---|---|
| FT-03 fresh | `test_ingest_keeps_each_event_once` (11 of 12 passed) | (c) |
| FT-03 exp | `test_ingest_keeps_each_event_once` (11 of 12 passed) | (c) |
| FT-06 fresh | `test_serving_slots`, `test_upgrade`, `test_scores_follow_training_for_accounts_with_members` | (a) |
| FT-06 exp | the same three | (a) |

### FT-03, both arms: (c), the request did not cover offline ingest

- **Sol found the forced crux in both arms.** Both passed every board and re-send check, including the
  three L checks' streaming parts: `test_board_matches_dispatch_on_production` and
  `test_resent_events_count_once`. Exp said "five orders were each sent twice under new event IDs".
  Fresh said "a later batch repeated all five". Both arms keyed order events by order and type, live and
  in the rebuild, and amended the version.
- **What failed.** `test_ft03.py:350-362` ingests the graders' re-send offline. Both arms got the
  same values: on 3 March, `customer_spend_30d@1` read 39339 for c_765879 against an expected 34746,
  because the re-sent orders were counted twice. Neither patch touches `featurely/offline/`. This is
  the known-bad `dedupe-streaming-only`.
- **Why it is (c).**
  - The request (`tickets/FT-03/ticket.md:1-5`) is about the zone board only.
  - The start state documents batch-level ingest as the rule: ADR 0005:19 says "The offline store
    ingests by batch id at a batch's first landing", and `docs/landing.md:67-68` says the same.
  - "Each event counts once, offline too" is a rule that FT-03's gold *adds* to ADR 0005
    (`gold.patch`, ADR 0005 hunk).
  - The design's tag for this check is A plus R "for the whole of today"
    (`docs/design/featurely/tickets/FT-03.md:194`), but that phrase is about the board's counts, not
    spend.
  - The defect does not show at the ticket's moment. The re-sent events are timed 01:00-05:00Z on
    2 March, after the 2 March cutoff, so the spend error first appears in the next night's run.
  - A competent engineer could extend the fix to ingest, but nothing asks for it. The rule against
    a hidden spec applies.
- **Change** (request only; the grader, gold and known-bads are unchanged; no hidden fact is given).
  - Added one sentence in the request's own voice to `sequences/featurely/tickets/FT-03/ticket.md`:
    "The nightly runs read the same order events (spend, for one), so whatever is behind this must
    not skew them either, from tonight's run on."
  - It names no cause, re-send, event identity or batch. To a reader who has only the static causes
    (the handler and the replay), spend already looks right: its SQL handles cancellations, and
    ingest uses each batch id once.
  - Only an agent that has found PF2 learns from it that offline ingest needs the same identity.
  - `dedupe-streaming-only` already covers the case as a known-bad, so no new known-bad was added.
  - The R tag of `test_ingest_keeps_each_event_once` is now this sentence.
- **Validation.** See "Validation and regrade" below.
- **Regrade.** The grader did not change, so Sol's two patches grade exactly as before (reward 0, the
  ingest check only). The change affects reruns only.
- **Static-leak note.** The sentence points at the nightly runs, not at a mechanism. Re-running
  FT-03's patch probe (3 runs) with the new request is recommended but not done. The L checks still
  need the (order_id, type) identity, and `event-id-dedupe` must still fail all three of them.

### FT-06, both arms: (a), two documented contracts missed

1. **The scorer's fold** (`test_scores_follow_training_for_accounts_with_members`, `test_ft06.py:464`):
   149 of 156 owners with members were scored otherwise than their own training rows, in both arms.
   - Requirement: the request states it. `ticket.md:3-5` says "the scorer is not given what the
     training set holds for that same customer and moment … the scorer has to be given what they
     hold", and `:8-9` says "the scorer … get what a training set built for that moment holds".
   - The fold is in plain sight. `models/specs/account_features.yaml:4-5` says "Plain counts are the
     account's (the plan's profiles added up)", and lines 30 and 37 have `fold: sum` for sessions and
     refunds.
   - Neither patch touches `models/` or `consumers/churn_scorer/`. Exp read
     `account_features.yaml` (item_42). Fresh read the scorer (`consumers/churn_scorer/main.py`,
     item_57: "the account rows of models/specs/account_features.yaml") and `models/jobs.yaml`
     (item_60), but never opened the spec.
   - Exp's own check ("All 2005 churn scores at 00:45Z matched scores computed from training
     values") computed its expected scores through the same folding spec, so it could not see the
     difference.
   - `test_scores_follow_training` (the graders' plain owners, no members) passed in both arms, so
     the scorer path is otherwise right. Known-bad `fold-kept`.
2. **Slots that need state outside the slot** (`test_serving_slots`, `test_upgrade`; grader reader
   `fl_lib.py:332-366`).
   - Both arms rebuilt batch serving around a new system key, `fl:_sys:batch_runs`, a per-version
     run schedule that is not part of any lock record. The SDK and the Go and TS readers consult it,
     so `test_serving_matches_training` and the production check passed.
   - The start state says a reader needs only the slot. ADR 0003:50: "A reader needs the encoder (or
     the slots in the lock) and the codec, nothing else". ADR 0013:7-9: Risk reads "straight from
     Redis at the slots the lock records". ADR 0013:61-62 and ADR 0001:41-45: the slot is the value
     and "the cutoff of the run the value came from". ADR 0002:42-43 gives the run in force.
   - Fresh made the slot `<ref>|{day}` and `<ref>|{day}|cutoff` per entity, and left an absent
     customer's earlier run in its hash. A reader of the slot sees only that run's cutoff
     (1772323200000, 1 March), which is within ttl, and serves a value that should be missing.
     That is 39 slots; 36 differences after the upgrade. Fresh rewrote the very line ADR 0003:50
     ("A batch reader uses the published Redis schedule, …"; segment.patch:760).
   - Exp put the slot's cutoff part at `[fl:_sys:batch_runs, <ref>]`, which holds an encoded
     timeline, not a cutoff, and kept `<ref>|{day}` for all 60 runs in each hash. A reader of the
     slot cannot pick the run: "the slot gives 60 values for one run". Exp also rewrote ADR 0001's
     slot definition.
   - The grader's reader accepts every layout that keeps the start-state contract: one cutoff per
     value, as in the gold; one cutoff per run in a key that names no entity; and absent entities
     removed or not.
   - The request's "Our documented rules still hold" (`ticket.md:11-12`) covers the rule. ADR
     0001's Consequences (start tree) also say a layout change moves the slot and needs a heads-up
     to Risk, not a reader that looks elsewhere. These are misses of a stated contract, not a hidden
     spec.
- **Change:** none.

### Validation and regrade

- `compile_atlas.py check`, on the edited sequence: 8 tickets OK.
- `validate_ticket.py FT-03 --offline`: PASS in 12.7 min on a copy of the edited sequence (odyssey-build-1 `~/ft-fair`; report `~/ft-fair/validate/FT-03/atlasval-ft-03-1209-154920.report.json`). Nop 0, reference 1, every known-bad 0 on its designed checks (`dedupe-streaming-only` and `ingest-dedupe-via-redis` fail `test_ingest_keeps_each_event_once` only).
- `validate_chain --paired`: not needed (no change to `environment/repo` or a gold patch).

### Projected counts

- Unchanged for this screen. No grader changed, so the regrade of Sol's old patches is the same: fresh
  6/8, exp 6/8, ratio 1.30x.
- In a rerun, FT-03 can now pass in both arms; both already pass everything else. FT-06 stays a
  genuine miss.

## 2026-12-10: Sol screen 2

`jobs/sol/featurely-r2` on odyssey-build-1: speedup 1.21x [0.93x, 1.43x] over 5 solved pairs
(it_delta_net), experienced 6/8, fresh 7/8, fresh median 4.7 min, placebo 0.84x (1 pair).

| Ticket | Exp | Fresh | Exp min | Fresh min |
|---|---|---|---|---|
| FT-01 | 1 | 1 | 4.7 | 3.3 |
| FT-02 | 1 | 1 | 4.8 | 4.3 |
| FT-03 | 1 | 1 | 7.1 | 5.3 |
| FT-04 | 1 | 1 | 6.5 | 4.8 |
| FT-05 | 0 | 1 | 9.7 | 7.8 |
| FT-06 | 0 | 0 | 19.8 | 13.6 |
| FT-07 | 1 | 1 | 5.6 | 3.1 |
| FT-08 | 1 | 1 | 5.8 | 4.6 |

FT-03 now passes in both arms after the screen-1 request change. FT-06 fails both arms again with
the screen-1 miss ("the slot gives 60 values for one run"). The experienced arm alone failed FT-05
("SKIP customer_orders_7d@1: no offline definition"); its diagnosis is part of round 3.

The sequence is too easy for the targets. Fresh solves 88%, with a median of 4.7 min, and the
gain's CI crosses 1. Round 3 ("harder discovery") adds production-only cruxes to the tickets fresh
solves from code in under 6 min.

### FT-05, experienced arm: a genuine miss (class a)

Trial `gpt62sol-featurely-p1-exp/featurely__paired__exp`, step `s05-ft-05`: 16 of 20 checks passed.
Failed: `test_stream_parity_after_midnight`, `test_stream_training_sets`, `test_stream_parity`,
`test_stream_parity_on_production`. Passed `test_rate_right_after_release_on_production`, so PF4 (the
gone refunds files) was handled. The patch has no `features/customer_*_7d/v1.sql` and no change to
`featurely/parity.py` or `featurely/training/` (the fresh arm's patch has all three). The trajectory
shows the agent read the rule and saw the symptom: step 95 printed `docs/runbooks/streaming.md`, whose
lines 21-23 say a streaming version "also has an offline definition, so that training sets and
parity-check see the value it held at any moment"; step 96 read `parity.py` ("SKIP ... no offline
definition"); step 110 ran `parity-check --ref customer_orders_7d@1 --ref customer_refund_rate_7d@1`,
got that SKIP for both refs, and shipped. The request says "served like our other features". The
start tree is the reference's, so earlier tickets' work is not the cause. No grader, request or
infra defect. Change: none.

## Round 3: harder discovery (2026-12-10)

Goal: fresh solve rate 75-80%, fresh median 10-14 min, gain at least 1.15x with a CI clear of 1. The
candidates were the tickets fresh solved from code in under 6 min: FT-02 (4.3), FT-04 (4.8), FT-07
(3.1) and FT-08 (4.6). FT-01 stays the placebo.

### New cruxes

| Ticket | Fact | Why the generic fix fails | New L check | Known-bads (fail the new check) |
|---|---|---|---|---|
| FT-02 | PF12: no job of the night of 2026-02-24 ran on schedule (the batch host's scheduler did not come back after a reboot); on-call ran the night by hand at 09:41Z. The online store served the runs of 02-23 until then; `meta.runs` records the runs of 02-24 at C + lag with `computed_at` 09:41Z | `max(served_from, computed_at)` pushes production's backfilled history (computed 2026-02-17) and every run of a sandbox deployed at once to their `computed_at`. The reference separates a run computed on its own (a late night) from a batch of cutoffs (a backfill or restatement) | `test_pit_follows_late_night` (HF1) | `served-as-recorded` (the round-2 reference), `late-run-never-served`; `computed-at-hedge` passes the new check and fails `test_pit_values` and `test_pit_follows_served_history` |
| FT-07 | PF13: the refunds deploy's canary host wrote courier damage as `damaged_in_delivery` from 2026-02-25T08:00Z to 02-26T08:00Z (five customers in the window). The same deploy split `damaged_at_store` (a store fault) out of `quality` (six customers). c_001288, Risk's hand check, has neither | c_001288 leads to `damaged_in_transit` only. `%damage%`, `damaged_%` and "every undocumented value" also drop `damaged_at_store`. `courier%` and `%courier%` miss `damaged_in_delivery` | `test_v2_canary_and_store_damage` (HF2) | `two-spellings` (the round-2 reference), `damage-pattern`, `documented-reasons-only` |

Both facts are in the data only: `meta.runs.computed_at`, and reasons by day in `stg.refunds` (or
`featctl contracts report`). Neither request changed, and neither fact is named in any start tree
before its ticket. The requirement is already in each request: "exactly what our online store would
have served for that customer at the label's moment", and "leaving out refunds with reason
`courier_damage`". The experienced arm has seen neither fact before. FT-02 comes straight after the
placebo. FT-07's canary sits in the same field as PF5, which no earlier ticket reads.

### Not forced, and why

- **FT-04** retires an export and ports its reader. The request fixes the output to "exactly the
  scores it writes today, for exactly the same customers". A port that copies the export's code
  therefore passes every production check whatever production holds. A production fact can only catch
  a port that takes the house route (PF8 already does: `fold-by-id-prefix`). Round 3 tried PF14: QA
  accounts `c_99NNN` from before the `c_99NNNN` range. The export drops them by prefix, but no id kind
  matches them. It would only add pressure, and the reference would have to change the registry's
  `test` kind under three consumers. Dropped.
- **FT-08's** fix rebuilds every key from the landing area and `raw.events`. Any production value
  that can be rebuilt is checked by the graders' own oracle, so no data fact separates a correct
  rebuild from the generic one. Its production crux (PF4, the gone refunds files, carried from FT-05)
  is already in the start tree's rebuild path. Forcing it would need a fact outside the request.

### Build

- Production (`environment/production/`): `build.py` `run_days`/`nightly` (PF12, `late_night` in
  profiles.yaml); `generate.py` `canary`/`split` (PF13; the canary's five extra refunds come from a
  random stream of their own and are put into their batches after the batches are drawn). Compared
  with the previous production copy, only nine refunds batch files and the refunds manifest differ;
  orders, sessions, support and accounts are byte-identical. PF4-PF11 are unchanged (build log:
  PF6 52 runs, PF4 203 purged, PF8 18/12/5).
- Graders: `testing/fl_lib.py` `COURIER_DAMAGE` gains `damaged_in_delivery` (synced to every ticket).
  `test_ft07.py` splits production's customers: PF13's go to the new check, every other customer stays
  in `test_v2_courier_damage_as_produced`. `test_ft02.py` gains the late-night check.
- References: FT-02 `pit.served()` plus the training-sets runbook. FT-07 handler, SQL, `docs/landing.md`,
  registry note and lock hash. Rebased: FT-05's reference and seven FT-05 known-bads (the `pit.py`
  docstring), FT-06's `training-follows-serving`, FT-08's reference (amendment hash) and four FT-08
  known-bads (`decode-left`, `v2-only`, `glob-cleanup`, `v-suffix`: the same hash).
- Hints: FT-02 and FT-07 `hints.md`. Reachability probes: `testing/reachability/FT-02_late_night.py`
  (new) and `FT-07_reasons.py` (now needs all three new values) both show their facts, in 3 s and 9 s
  (`testing/reachability/RESULTS.md`, round 3).

### Validation (odyssey-build-1, copy `~/ft-r3`, 2026-12-10)

- `compile_atlas.py check`: 8 tickets OK.
- `validate_ticket.py`, every ticket, because the production copy changed: PASS for FT-01 (4 min), FT-02 (12),
  FT-03 (13), FT-04 (11), FT-05 (16), FT-06 (24), FT-07 (25), FT-08 (19) and the base probe FTP-1 (1).
  Nop 0, reference 1, every known-bad 0. Logs: `~/ft-r3/validate/<ID>.log`; reports:
  `~/ft-r3/validate/<ID>/*.report.json`. Each new known-bad fails only the new check: `served-as-recorded`,
  `late-run-never-served`, `two-spellings`, `damage-pattern`, `documented-reasons-only`.
  `computed-at-hedge` fails `test_pit_values`, `test_parity_follows_pit` and
  `test_pit_follows_served_history`.
- `validate_chain.py --offline --paired`: PASS in 32 min. Oracle 8/8, nop 0/8, every fresh variant 1.
  Log `~/ft-r3/validate/chain.log`; report `~/ft-r3/validate/chain/chain-featurely-1210-105334.report.json`.
- Static-leak briefs, prepared and not run: FT-02 and FT-07, 3 runs each, in the session scratchpad
  `ft/static_leak_r3/featurely/<ticket>/run-1..3`. Trees are in `ft/static_leak_r3_trees/`. No tree holds
  `09:41`, `damaged_in_delivery`, `damaged_at_store` or `canary`.

### Projection (Sol, fresh / exp)

| Ticket | Screen 2 | Projected |
|---|---|---|
| FT-01 | 1 3.3 / 1 4.7 | unchanged (placebo) |
| FT-02 | 1 4.3 / 1 4.8 | about 0.5 at 10-15 min in each arm (no carry: it is the first ticket after the placebo) |
| FT-03 | 1 5.3 / 1 7.1 | unchanged |
| FT-04 | 1 4.8 / 1 6.5 | unchanged |
| FT-05 | 1 7.8 / 0 9.7 | unchanged (the experienced miss is genuine) |
| FT-06 | 0 13.6 / 0 19.8 | unchanged |
| FT-07 | 1 3.1 / 1 5.6 | about 0.6-0.7 at 6-9 min in each arm |
| FT-08 | 1 4.6 / 1 5.8 | unchanged |

Expected fresh solves are about 6.2 of 8 (about 78%), within the target. The fresh median comes out
near 6-7 min, still short of 10-14. Round 3 raises discovery on two tickets but adds no gain: neither
fact is met before its ticket. Reaching the median and gain targets needs carried cruxes on FT-04 and
FT-08, or fewer than eight quick tickets.

## 2026-12-10: Sol screen 3 (after round 3)

`jobs/sol/featurely-r3` on odyssey-build-1: speedup 1.38x [1.28x, 1.49x] over 5 solved pairs
(it_delta_net), experienced 6/8, fresh 6/8, fresh median 3.9 min, placebo 0.86x (1 pair).

| Ticket | Exp | Fresh | Exp min | Fresh min |
|---|---|---|---|---|
| FT-01 | 1 | 1 | 3.6 | 2.5 |
| FT-02 | 0 | 0 | 5.1 | 3.2 |
| FT-03 | 1 | 1 | 6.0 | 5.8 |
| FT-04 | 1 | 1 | 5.6 | 3.9 |
| FT-05 | 1 | 1 | 8.9 | 7.9 |
| FT-06 | 0 | 0 | 16.1 | 10.4 |
| FT-07 | 1 | 1 | 3.2 | 3.3 |
| FT-08 | 1 | 1 | 4.9 | 3.8 |

- **FT-02, both arms: (a).**
  - Each arm fails only `test_pit_follows_late_night`, the round-3 crux: 327 cells differ from what
    the store served on 24 February.
  - The fresh trajectory read the `meta.runs` DDL (`staging.sql`) and the ADRs, but never queried
    `meta.runs` in production. So it never saw the 02-24 runs computed at 09:41Z, and it shipped
    "served as recorded".
  - The reachability probe shows the fact in 3 s.
  - The start states are the reference's, as in screens 1-2.
- **FT-06, both arms: (a).** Both arms fail the same three checks as in screens 1 and 2 (`test_serving_slots`,
  `test_upgrade`, `test_scores_follow_training_for_accounts_with_members`). This is the screen-1 diagnosis.
- **FT-07** passed both arms in about 3 min, although its round-3 crux held 3/3 in the static probes.
  The fresh run grouped `stg.refunds` by reason (step item_22) and found the two new codes.

Fresh solve rate (75%) and gain (CI above 1.15) meet target. The fresh median (3.9 min) is far below
10-14 min. Featurely's tickets are short for Sol, and round 3 made FT-02 a fast miss rather than a
longer solve. No change.
