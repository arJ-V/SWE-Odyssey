# schedgrid

<!-- sequence: schedgrid | ticket prefix: SG | tool: schedctl -->

Status: design for the owner's review, 2026-12-06. Nothing under `sequences/` exists or was
changed. Written to the version 2 rules from the start: [PRINCIPLES.md](../../PRINCIPLES.md) sections
6-7 (7.8 judged by patch pass rate), [HARDENING.md](../HARDENING.md) section 7 including the
over-fix rule of the relaybox pilot, [BUILD.md](../BUILD.md), [PLATFORMS.md](../PLATFORMS.md),
[DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), [QA_RUBRIC.md](../QA_RUBRIC.md),
[REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md) and the schedgrid entry of [PORTFOLIO.md](../PORTFOLIO.md),
which this design improves on (section 14). The worked examples are relaybox's
[HARDENING-V2.md](../relaybox/HARDENING-V2.md) and its v2 pilot results
(`sequences/relaybox/testing/static_leak/RESULTS.md`).

| | |
|---|---|
| Sequence id | `schedgrid` |
| Ticket prefix | `SG` |
| Tool | `schedctl` (Go, wrapper `bin/schedctl`); gate as an external binary `sg-gate` |
| Platform | `compose` |
| Services (reset every step) | `db`: Postgres 16.4 (production restored from a template database at every start); `blob`: the platform blob store `odyssey-blobstore` ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md); production checkpoints as its read-only seed, writes on tmpfs); `fleet`: the simulated cluster's node agents (built from the base's `cmd/sg-fleet`, production behaviour from a read-only bind mount) |
| App processes in main | `schedd` (Go), `ckptd` (Python), `sg-report` (Python, on demand) |
| Languages | Go 1.22.12; Python 3.12.7 (SDK, `ckptd`, `sg-report`); SQL |
| Time budget | 1800 s per ticket; verifier 900 s |

## 1. The system

An ML training-job scheduler for one research organisation's GPU cluster: 14 teams, three node pools
(`pool-h100` 12 nodes × 8, `pool-a100` 16 × 8, `pool-l4` 20 × 4), about 9,000 jobs over the 90 days
production has run. Researchers submit jobs and sweeps (array jobs) through the Python SDK or
templates on schedules. `schedd` runs one **tick** per simulated minute: it collects what the node
agents report for that tick, expires grace periods and reservations, admits, orders the queue,
places through registered filters, reserves gangs, launches, preempts and accounts usage. Training
code checkpoints into the S3-compatible object store through the SDK's checkpoint library; `ckptd` verifies checkpoints and
marks them in Postgres; restarted attempts resume from them. The cluster is simulated: `fleet` is
a deterministic model of the node agents (launch, run at a workload's step rate, write checkpoints,
exit, fail on a bad node, keep logs), stepped by `schedd` once per tick, so the whole system is a
function of database state, object store state, fleet state and the tick number.

The sequence fixes preempted runs that never give their GPUs back, untangles a pool that two large
gangs deadlocked, adds team quota pools, makes restarts resume from the last verified checkpoint,
adds InfiniBand island placement, retires the ssh runner, switches the queue to fair-share and ends
with sweep trials that overwrite each other's checkpoints.

**What makes it a v2 design.** The repository is the codebase; the running system is production.
Production's state was made by 90 days of real operation of the base code plus an operator
script: hand-made reservations, a quota loan, a fair-share boost, drained nodes, a network re-cabling
that the node labels record, ssh nodes' login environment, checkpoints written in a layout the
current code no longer knows, and sweep trials whose checkpoints collided. None of it is in the
repository. Six of the seven non-placebo tickets turn on one of those facts, and for each the
natural careful fix written from the repository fails a graded check because of a production row,
object or peer behaviour (section 11).

### Stack and pins

| Piece | Pin |
|---|---|
| Go | 1.22.12, `GOTOOLCHAIN=local`, `GOPROXY=off`, module cache warm; `pgx/v5 v5.7.1`, `minio-go/v7 v7.0.80`, `chi/v5 v5.1.0`, `yaml.v3 v3.0.1`, `go-cmp v0.6.0` |
| Python | 3.12.7 (python-build-standalone via `uv 0.4.30`, baked), venv `/opt/sg-venv` built offline from a wheelhouse: `httpx 0.27.2`, `pydantic 2.9.2`, `psycopg[binary] 3.2.3`, `minio 7.2.10`, `PyYAML 6.0.2`, `pytest 8.3.3` |
| Postgres | `postgres:16.4-alpine`, by digest |
| Object store | the platform's `odyssey-blobstore` (Go, stdlib only; [PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md)), target `blob` on `alpine:3.20.3` by digest, seed from the `production` stage. No MinIO server (ruling 5); `minio-go` and `minio` above are the stock S3 client libraries the store's conformance suite runs |
| Fleet | Alpine 3.20 image target building `cmd/sg-fleet` from the **base** commit at image build |
| Grader venv | `/opt/atlas-grader` plus `psycopg[binary]`, `PyYAML`; object reads through the platform's stdlib `blob_client.py` |

**Environment hygiene.** Debian's `/etc/profile` resets `PATH` in a login shell (relaybox lost
about 65 s per fresh run to this). The `toolchain` stage links `go`, `gofmt`, `python3.12`,
`pytest` and `uv` into `/usr/local/bin` and writes `/etc/profile.d/10-sg.sh` (`/usr/local/go/bin`,
`/opt/sg-venv/bin`, `/opt/sg-tools/bin`). `sg-gate` resolves `go` and the venv's interpreter by
absolute fallback. `UV_OFFLINE=1`, `PIP_NO_INDEX=1`. Every generator (production, fleet behaviour,
SDK vectors) is seeded and byte-reproducible; `schedctl gen` output is sorted and carries no
timestamps or paths.

## 2. Platform

### Services

| Service | Image | Data | Reset | What it holds |
|---|---|---|---|---|
| `db` | `postgres:16.4-alpine` | tmpfs | restart re-runs initdb | schemas `sched` (builder-owned), `platform` (NOLOGIN owner: tick clock, platform functions); database `schedgrid` copied from template `schedgrid_production` |
| `blob` | `odyssey-blobstore`, target `blob` (seed baked from the `production` stage, read-only root filesystem) | tmpfs `/data`, `/run/blob` | restart: the seed is production again, no copy (PLATFORM-BLOBSTORE section 3); ready in under 2 s | buckets `ckpt` (checkpoints), `artifacts` (logs, eval outputs); healthcheck `blobstore health` |
| `fleet` | `environment/platform/fleet` target (Alpine, `sg-fleet` from base) | tmpfs `/run/fleet` | restart loads `/etc/sg-fleet/production/` (read-only bind): `cluster.yaml`, `workloads.yaml`, `state-T0.json` | 48 node agents, labels, node login env (ssh), launches running at T0, attempt logs of the last 90 days, the true lineage of every checkpoint object |

The controller restarts all three at setup and at grade-reset (`[platform] reset = ["db", "blob",
"fleet"]`). Every data directory is tmpfs; the fleet's bind is read-only, which the controller allows
(relaybox's `customers` proved it); the blob seed is in the `blob` image itself. Nothing under `environment/platform/` is mounted into `main`.

**`fleet` sessions.** The fleet keeps named sessions. `production` is the default, loaded from
`state-T0.json`. `POST /v1/sessions {"from": "production@T0" | "production"}` clones a session;
`schedctl rehearse` uses one, so a rehearsal never advances production. A step is `POST
/v1/sessions/<s>/step {tick, launches, kills}` and returns the tick's events; a repeated step for a
tick already processed returns the cached response, so a `schedd` restart mid-tick is harmless.

### Identities

The hook `environment/platform/credentials` issues:

- **builder** (`/shared/agent/credentials.env`): Postgres role `builder` (owns `sched`, may
  `CREATEDB` for rehearsals, may call `platform.tick_advance(n)`, cannot rewind the clock); blob
  key `sg-builder` (read, list, write, delete on `ckpt`, `artifacts` and their clones; `create` on
  `ckpt--*` and `artifacts--*`, which makes rehearsal clones; no journal); fleet token with
  the agent API (`step` for sessions, `nodes`, `nodes/<n>/env`, `logs`, `sessions`), written into
  the service with `odyssey-service write fleet /run/fleet/tokens` and `signal fleet HUP --wait-log
  'tokens reloaded'`.
- **verifier** (test.sh only, revoked after grading): Postgres superuser for catalog and platform
  objects only; `sg_reader` (`pg_read_all_data`, `BYPASSRLS`, nothing else) for data in `sched`, with
  `search_path=pg_catalog,pg_temp`; blob key `sg-verifier` (read and list all, `journal`, `digest`); fleet verifier token, which also
  opens `/v1/truth/*` (launch outcomes, the env a launch saw, ssh sessions opened, the lineage of
  every object written and loaded).

Blob keys are written by the hook with `odyssey-service write blob /run/blob/keys.json` and loaded
with `odyssey-service signal blob HUP --wait-log 'keys reloaded'` (PB6). The fleet's own key
(`sg-fleet`: read, list, write on `ckpt`, `artifacts` and their clones) is a static platform
identity in the seed, never visible in `main`. There is no admin key.

### How production is seeded behind the wall

`environment/platform/production/build.py` (outside `environment/repo`) generates all of production
from the base commit:

1. starts a scratch Postgres, a scratch `odyssey-blobstore` in generator mode (objects stamped with
   the tick time of their write) and a scratch `sg-fleet` built from the base;
2. applies the base migrations;
3. runs the **base `schedd`** from tick 0 (2026-09-01T00:00Z) to T0 = tick 130,140
   (2026-11-30T09:00Z), with a seeded submission program (`program.yaml`: 14 teams' jobs, sweeps
   and schedules) and an operator script (`operators.yaml`: `schedctl` commands at given ticks:
   reservations, drains, quota and weight changes, kills, the re-cabling);
4. switches the fleet's workload images from the old SDK (legacy checkpoint layout) to the current
   one at tick 21,600 (2026-09-16), which is how legacy checkpoints exist;
5. asserts every designed triggering case (section 5.3) and fails the build if one is missing;
6. writes `initdb/30-production.dump` (`pg_dump -Fc` of `sched`, owner `builder`),
   `blob-seed/` (the store's canonical snapshot, `POST /_blob/admin/snapshot`; `blobstore seed
   check` passes), `fleet/production/state-T0.json`, and `production.json` (the facts graders
   use).

**Where it runs (ruling 2).** `build.py` runs in a `production` stage of `environment/Dockerfile`
(about 8 minutes, inside `build_timeout_sec`); the `db`, `blob` and `fleet` targets copy its
outputs, and no generated output is committed. `production.json` is the exception graders need at
compile time: it is committed under `sequences/schedgrid/testing/` (ids, ticks and integers only,
independent of architecture) and the stage fails the build if its regenerated copy differs.

Because the history is produced by the base code, the incidents in production are genuine
consequences of the planted defects meeting the operator script, not hand-written rows. Fast-
forward: ticks with no event and no runnable work are skipped in batches, so a build takes about 8
minutes. Because the stage runs at every image build, a change to a base migration or to
`internal/sim` regenerates production automatically; if it moves a graded fact, the stage's
comparison with the committed `production.json` fails the build, and the facts are re-pinned and
every ticket re-validated.

At every `db` start, `initdb/30-production.sh` restores the dump into `schedgrid_production`, marks
it `datistemplate, datallowconn=false`, and creates `schedgrid` from it with `STRATEGY FILE_COPY`
(P1). `deploy --all` then finds every base migration applied (the dump's `schema_migrations` holds
the same checksums) and applies only the chain's own steps: the start state is production plus the
earlier references as releases, which is what PRINCIPLES 3 means by "redeployed".

### Grader trust

Graders take every house fact from the start state or from `tests/production.json`, never from the
agent's tree. As grader account `sggrader` (uid 2141, `[platform].accounts`), the grader builds
`schedctl` from `ATLAS_START_REPO` in its own run home before anything of the agent's runs, uses the
frozen `sg-gate` and SDK verifier from `/opt/sg-grader/` (sha256 manifest in `tests/`), spawns the
grading copy's `schedd` and `ckptd` as `nobody` with the builder identity, reads Postgres through
`sg_reader`, the object store through `sg-verifier` (the platform's `blob_client.py`) and the fleet's `/v1/truth/*` with the verifier token. The
verifier never runs builder code inside the database (PLATFORMS, Privileges).

## 3. Platform facts to probe (BUILD phase 1)

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | `CREATE DATABASE schedgrid TEMPLATE schedgrid_production STRATEGY FILE_COPY` of a ~60 MB database takes under 2 s on tmpfs (Postgres 16) | reset, rehearse, every ticket | time it in the `db` container | `pg_restore -j 4` straight into `schedgrid` (about 6 s); rehearse uses the same |
| P2 | A restart of a tmpfs `db` re-runs `docker-entrypoint-initdb.d`, and the healthcheck passes only after `30-production.sh` | reset | relaybox P-fact, re-run here | none needed (proven on relaybox) |
| P3 | The platform store's probes PB1-PB13 ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md) section 6) pass on the probe box; schedgrid is the store's first user, so they run before its build is authorised (ruling 10) | reset; identities; SG-04, SG-08 | the platform probes | the fallbacks listed there |
| P4 | The generator's scratch store, driven by the base `sg-fleet` (minio-go) and SDK (minio-py), produces a byte-identical `blob-seed/` on two builds and on x86_64 and arm64; seeded objects keep their user metadata and tick-time `LastModified` | reset; SG-04, SG-08 | build twice on each architecture, compare `/_blob/digest` | none: a failure is a generator or store bug |
| P5 | The seed (about 6,800 objects, 30 MB) is ready in under 2 s after a `blob` restart (PB4 covers 20,000 objects) | reset budget | ten cold restarts | none needed |
| P6 | The store has no versioning, so `PutObject` to an existing key replaces it (last writer wins, arrival order); `ListObjectsV2` returns keys in UTF-8 byte order (`step_10000` before `step_9500`) | SG-04 (a listing trap), SG-08 (clobbering) | two writers, one key; a listing | none needed: specified behaviour of the store (PLATFORM-BLOBSTORE section 2), covered by PB1 |
| P7 | `INSERT ... ON CONFLICT (path) DO UPDATE SET sha256=..., state=...` keeps columns it does not set (`job_id`, `attempt_id`) | the production state of SG-08 (base `ckptd`) | psql | none needed |
| P8 | Go `encoding/json` and `pgx` give byte-stable output for the tick digest when keys are sorted by `pkg/detsort` | determinism (H1) | replay 1,000 production ticks twice | digest only ids and integers |
| P9 | `sg-fleet` is deterministic: the same session state and step request give the same response, across processes and restarts | every L check | step 2,000 ticks twice from T0 in two fresh services, compare responses | none needed: the sequence owns it; a failing probe is a bug to fix |
| P10 | A login shell (`bash -l`) in main finds `go`, `python3.12`, `pytest`, `schedctl`, `sg-gate` | hygiene | `bash -lc 'command -v ...'` as root and as `nobody` | none needed |
| P11 | `PutObject` with `If-None-Match: *` refuses an existing key (412) through the pinned minio-go and minio-py (store PB8) | SG-08 (one reference design; not required) | put twice | the reference refuses in `ckptd` and the SDK instead; no check depends on it |

## 4. Base repository plan

### Size target and why

**About 1.25 M characters of hand-written code, tests and docs, about 430 files, excluding
`gen/`, lock files and `sim/clusters/*.yaml` fixtures.** Sol's exec tool returns about 40k
characters per call; at 1.25 M a bulk read is about 30 calls and 300k tokens, so a fresh agent must
navigate to the subsystem a symptom leads to (150-300k for any one ticket) and the experienced arm
must work from what it condensed. Real schedulers in this class (Slurm plugins plus site tooling,
Volcano, Kueue, Armada) are larger. No filler: every subsystem below is a consumer some ticket must
keep whole (L5).

### Layout

| Path | Files | Chars | Contents | Kept whole by (L5) |
|---|---|---|---|---|
| `cmd/schedd`, `internal/api` | 34 | 130k | HTTP/JSON API (`/v1/jobs`, `/v1/jobs/{id}/why`, `/v1/templates`, `/v1/schedules`, `/v1/teams/{t}/...`, `/v1/pools`, `/v1/reservations`, `/v1/dash/*`), auth by team keys, idempotent submit | every ticket |
| `internal/tick` | 16 | 70k | the tick loop and its stages, leader lease, tick digest, `tick_log` | SG-01, SG-02, SG-07 |
| `internal/sched` | 18 | 75k | queue ordering (priority class, then submit order at the base), preemption and grace, requeue, attempts, schedules (recurring submits from templates), array jobs | SG-01, SG-03, SG-07, SG-08 |
| `internal/place` | 24 | 105k | filter registry and filters (`pool`, `gpus`, `taints`, `reservation`, `drain`), scorers, gang assembly and holds, `reserve.go` (the only allocation writer), reservations | SG-02, SG-03, SG-05 |
| `internal/runner/{fleet,ssh}`, `internal/fleetclient` | 14 | 55k | fleet runner (launch via the fleet API with env and secret refs); ssh runner (sources the node's `/etc/sg/env`, runs the v1 command string) | SG-04, SG-06 |
| `internal/sim`, `cmd/sg-fleet`, `sim/` | 30 | 120k | the fleet model (nodes, workloads, step rates, checkpoint writing in both layouts, failures, logs, ssh), scenario runner, dev cluster `dev-small` and scenarios | every ticket (dev testing) |
| `internal/store`, `db/migrations` (0001-0038, from a squashed baseline) | 40 | 85k | pgx store, job state machine and guard, migrations | every ticket |
| `internal/config`, `internal/ops` | 14 | 50k | config ledger, operator overrides and their audit, ops ledger and `go` ops registry | SG-02, SG-03, SG-06, SG-07 |
| `internal/accounting` | 10 | 45k | usage intervals, decay, fair-share report (advisory at the base) | SG-01, SG-03, SG-07 |
| `pkg/{artifact,simclock,detsort,reasons,specs,secrets}` | 18 | 60k | checkpoint layout, tick time, deterministic ordering, reason codes, job spec v1/v2, secret refs | SG-03 to SG-08 |
| `cmd/schedctl` | 30 | 125k | the house tool (section 7) | every ticket |
| `sdk/python/schedgrid` | 34 | 115k | client, `JobSpec` v1/v2 builders, sweeps, generated reasons and models, `ckpt` (writer, reader, layout), CLI `sg` | SG-03, SG-04, SG-05, SG-06, SG-08 |
| `services/ckptd` | 12 | 45k | Python verifier: claims `written` rows, hashes shards against `MANIFEST.json`, marks `verified` or `corrupt`, upserts rows by path | SG-04, SG-08 |
| `services/sg-report` | 12 | 45k | Python finance and capacity reports: GPU-hours per team and pool, quota use, fair-share; CSV export to `artifacts/reports/` | SG-01, SG-03, SG-07 |
| `templates/` | 16 | 25k | the platform team's own template library (v2 examples, two v1 examples kept for the docs) | SG-06 |
| `docs/` | 40 | 170k | `architecture.md`, `api.md`, ADRs 0001-0012, 10 runbooks, 5 postmortems of *other* incidents, SDK guide | every ticket |
| Go tests | 45 | 150k | unit and scenario tests (`go test ./...` about 50 s warm) | both arms run them |
| Python tests | 20 | 55k | SDK, `ckptd`, `sg-report` (`pytest` about 15 s) | both arms run them |
| `api/`, `tools/gate/allowlist.yaml`, `deploy/` | 14 | 20k | `openapi.yaml`, `openapi.lock`, `reasons.yaml`, `artifact-layout.json` (shared vectors); gate allowlist; `deploy/components`, `deploy/config/defaults.yaml` (fresh-install defaults), empty `deploy/config/` and `deploy/ops/` ledgers | every ticket |

Not in the repository: any production id beyond what an API description needs, the ledgers' applied
steps (pruned, ADR 0008), seed data other than the dev fixture `db/seed/dev.sql` (one dev team, no
history, loaded by `schedctl dev seed` into a scratch database), the gate's source (`environment/
platform/gate/`), and anything describing the re-cabling, the legacy checkpoint layout, the ssh
nodes' login environment, operator actions or incidents in production.

### House mechanisms (gate `schedctl verify` runs `sg-gate --repo .`)

Every finding is one line `FAIL <rule>  <where>: <what>`, then `verify: N rule(s), M finding(s)`;
it names the rule and the place, never the fix. `sg-gate rules` lists each rule with one line and
the ADR it enforces.

- **H1 Tick determinism** (ADR 0001). A tick is a function of database state, fleet reports and the
  tick number. Business time only from `pkg/simclock`; decision queries have a total `ORDER BY`;
  map iteration in `internal/{tick,sched,place,accounting}` goes through `pkg/detsort`; each tick
  writes `tick_log(tick, digest)`. `schedctl replay --from T --to T'` re-runs those ticks on a
  template copy with a cloned fleet session and compares digests.
  `FAIL H1-clock  internal/sched/fairshare.go:41: time.Now outside pkg/simclock`;
  `FAIL H1-order  internal/place/island.go:88: SELECT without total ORDER BY in a decision package`.
- **H2 Gangs, holds and reservations** (ADR 0003, 0006). Only `internal/place/reserve.go` writes
  `allocations`, all-or-nothing per gang in one transaction. A gang of at least
  `gang.assembly_min_nodes` nodes may *hold* nodes as they free up; at most one gang assembles per
  pool, the oldest eligible by (priority class, submit tick, id); an assembler that has not
  completed within `gang.assembly_max_ticks` releases its holds and goes behind the next eligible
  gang. Reservations hold named nodes for an owner; a reservation without an end exists only under
  a compute agreement (ADR 0006), everything else ends. `FAIL H2-alloc-write ...`.
- **H3 Artifact layout** (ADR 0005). Checkpoint paths come only from `pkg/artifact`:
  `ckpt/<job key>/attempt_<n>/step_<s>/{MANIFEST.json, shard-NNN.bin}`; the Go and Python layouts
  must reproduce `api/artifact-layout.json`; only `ckptd` sets `checkpoints.state`; a verified
  checkpoint is immutable. `FAIL H3-path`, `FAIL H3-vectors`, `FAIL H3-ckpt-state`.
- **H4 Filters and reasons** (ADR 0004). A placement or admission filter is registered with its
  order in `internal/place/filters/registry.go` and returns `reasons.Reason{Code, Detail}`; codes
  live in `api/reasons.yaml`; `schedctl gen` regenerates `sdk/python/schedgrid/reasons.py`;
  `schedctl dry-run` and `/v1/jobs/{id}/why` show the first failing filter. `FAIL
  H4-reason-registry`, `FAIL H4-filter-registry`, `FAIL H4-sdk-reasons`.
- **H5 Ledgers and live configuration** (ADR 0007, 0008). Live settings are `sched_config` rows
  (`key, value, source, set_tick, until_tick, reason`) with every change in `config_audit`.
  Operators change them with `schedctl config set --reason [--until]`; a release changes them only by
  a config step `deploy/config/NNNN_<name>.yaml` (`set`/`unset`, each with a reason) applied once by
  `deploy --component config`. Data repairs are ops steps `deploy/ops/NNNN_<name>.yaml` (`kind:
  sql | go`, `go` ops registered in `internal/ops/registry.go`). Migrations change schema only.
  Applied steps are pruned from the tree; `schedctl config ledger` and `ops list` show the full
  ledgers; deploy refuses a number at or below the highest applied (`deploy: config step 0003_x:
  number 0003 already used by applied step 0003 (see schedctl config ledger)`). Secret values live
  only in `secrets` (sealed) and reach a launch by reference. `FAIL H5-migration-rows`, `FAIL
  H5-ledger-number`, `FAIL H5-secret-literal`.

### House conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Job states `queued, assembling, running, preempting, succeeded, failed, cancelled, lost`; transitions in `job_transitions`, trigger raises `SG001 illegal job transition preempting->failed` | Postgres |
| C2 | Job spec v1 (`runner: ssh|fleet`, `command` string) and v2 (fleet only, `argv`, `env`, `secrets`, `tolerations`, `placement`); `schedctl check-manifests [--live]` checks `templates/` and production templates | tool |
| C3 | API evolves additively: `api/openapi.yaml`, `openapi.lock`, `schedctl api-lint`, `schedctl gen` (Go types, SDK models) | gate `H4-*`, `api-lint` |
| C4 | Attempt `n` starts at 1 and increases with every launch of a job; requeue after preemption or failure is a new attempt | ADR 0002 |
| C5 | Usage intervals open at launch, close when GPUs are reclaimed; decayed usage `U = Σ gpu_ticks · 2^(-(now-t)/half_life)` with `fairshare.half_life_ticks`; normalized shares from `fairshare_weights` per pool (ADR 0009) | `sg-report`, `fairshare report` |
| C6 | Taints `key=value:NoSchedule|PreferNoSchedule` in `node_taints`, tolerations in the spec | `taints` filter |
| C7 | Restarted attempts get `SG_RESUME_URI` and `SG_RESUME_STEP` in their launch environment when resuming (introduced by SG-04, ADR 0005 amended) | SG-04 on |

### Fact ledger

Kinds: **H** house mechanism, **C** convention, **P** platform, **D** production data (hidden:
the static-leak probe must not name it). "Revealed by" is the earliest ticket whose reference path
makes the solver meet it.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Tick purity, digest, replay | ADR 0001, `sg-gate` | SG-01 | all |
| H2 | H | Gang holds, one assembler per pool, reservations | ADR 0003, 0006, `schedctl inspect-cluster` | SG-02 | SG-02, SG-05, SG-07 |
| H3 | H | Checkpoint layout, vectors, ckptd owns state, immutability | ADR 0005, `sg-gate` | SG-04 | SG-04, SG-06, SG-08 |
| H4 | H | Filter registry, reason codes, generated SDK reasons | ADR 0004, `sg-gate` | SG-03 | SG-03, SG-05 |
| H5 | H | Config and ops ledgers, pruning and numbering, no secret literals | ADR 0007, 0008, deploy refusal, `sg-gate` | SG-02 | SG-02, SG-03, SG-04, SG-06, SG-07, SG-08 |
| C1-C7 | C | as above | as above | SG-01 (C1, C4, C5), SG-03 (C3), SG-04 (C7), SG-06 (C2) | |
| D1 | D | Live config differs from `deploy/config/defaults.yaml`: `preemption.grace_ticks` 15 (repo 10), `fairshare.half_life_ticks` 1440 (repo 4320), `gang.assembly_max_ticks` 240 (repo 120) | `schedctl config show --source` | SG-01 | SG-01, SG-02, SG-07 |
| D2 | D | pool-h100: `h100-h1-n4` drained (and broken in the fleet), standing reservation `res-0398` (frontier, CA-2026-11), open-ended `res-0412` made for recsys' launch week ("release after the launch on Nov 21") | `schedctl inspect-cluster pool-h100`, `reserve history` | SG-02 | SG-02 |
| D3 | D | Quota changes by hand: robotics lent 16 H100 to tabular on 2026-11-06 "until Nov 20", never reverted; frontier renewed 64 → 96 on 2026-11-18 (CA-2026-11) | `schedctl config history 'quota.*'` | SG-03 | SG-03 |
| D4 | D | Jobs started before 2026-09-16 checkpoint in the legacy layout `ckpt/<job>/ckpt-<step>/` with a text `MANIFEST` and a `COMMITTED` marker; robotics' `policy-pt-17` last committed 41,000, uncommitted 41,500 | `schedctl artifacts ls`, `ckpt inspect` | SG-04 | SG-04, SG-08 |
| D5 | D | Leaf switches are recorded only as node label `fabric.sg/leaf` reported by the fleet; pool-a100 leaves hold 6, 6 and 4 nodes and cut across racks | `schedctl nodes list -o labels` | SG-05 | SG-05 |
| D6 | D | ssh nodes' login env: `SG_DATA_ROOT`, `SG_SCRATCH` (per pool values) and `SG_LAKE_TOKEN` (secret; production secret ref `lake-token`); three v1 templates are still scheduled | `schedctl nodes env`, `templates list --live`, `schedules list`, `secrets list` | SG-06 | SG-06 |
| D7 | D | Fair-share weights: vision boosted 2 → 6 on 2026-11-09 ("CVPR crunch", no end); frontier renewed 7 → 9 on 2026-11-18 (CA-2026-11) | `schedctl fairshare history` | SG-07 | SG-07 |
| D8 | D | vit-g-sweep-12's trials 3, 5 and 6 wrote attempt-2 checkpoints to shared paths; which trial's bytes sit at each path is recorded only in the fleet's attempt logs | `schedctl attempts log` | SG-08 | SG-08 |
| D9 | D | Production topology: 14 teams, 3 pools, 48 nodes, T0 = tick 130,140, fleet sessions, rehearsal | `schedctl inspect-cluster`, README | SG-01 | all |

**Pretraining test (S4).** General knowledge, carrying no experience by itself: all-or-nothing gang
scheduling and backfill holds, fair-share by decayed usage (Slurm's classic factor), taints and
tolerations, checkpoint-and-resume, S3 last-writer-wins, idempotent submit. What is this system's
and carries: the ledgers and their numbering (H5), the operator history tools and what agreements
look like in them (D2, D3, D7), the tick tools and fleet sessions (D9), the filter and reason
contract (H4), the checkpoint layout and `ckptd` (H3), and the production world itself.

## 5. The production world

### 5.1 Contents at T0 (tick 130,140, 2026-11-30T09:00Z)

| Area | Contents | Used by |
|---|---|---|
| Teams | 14: frontier, nlp-core, speech, vision, alignment, recsys, robotics, tabular, evals, infra-bench, safety-evals, multimodal, data-eng, interns; team keys | all |
| Nodes and taints | 48 nodes. Taints: `h100-h1-n4` `maintenance=drain:NoSchedule` (RMA-3312; the fleet fails any launch there with XID 79 two ticks in); `a100-a3-n2` `gpu-ecc=degraded:NoSchedule`; all of pool-l4 `workload=eval:NoSchedule` | SG-02, SG-05, SG-06 |
| Labels (fleet) | `topology.sg/rack` on every node; since 2026-10-21 also `fabric.sg/leaf`: pool-a100 `leaf-a1` = a1-n1..n4 + a2-n1, a2-n2; `leaf-a2` = a2-n3, a2-n4 + a3-n1..n4; `leaf-a3` = a4-n1..n4; pool-h100 leaves follow racks | SG-05 |
| Live config (D1) | 47 applied config steps, 212 operator changes in `config_audit` | all |
| Reservations | `res-0398` frontier standing on `h100-h3-n3,n4` (reason cites CA-2026-11, last used 10 days ago by the fortnightly `frontier/launch-rehearsal`, next run at T0+5,760); `res-0412` recsys on `h100-h2-n3,n4`, no end, reason "recsys launch week per CA-2026-09 launch support; release after the launch on Nov 21", last used 9 days ago; `res-0420` evals on `l4-r5-n1..n4` with an end | SG-02 |
| Gangs in pool-h100 | `frontier/pretrain-7b-r4` (64 GPUs, submitted T0-2,100) holds 4 nodes; `nlp-core/lm-70b-ft` (48 GPUs, T0-1,900) holds 3; 56 GPUs idle for 36 hours | SG-02 |
| Gang in pool-a100 | `speech/asr-xl-41` (32 GPUs) holds 3 nodes, legitimately the only assembler there; older 8- and 16-GPU jobs queued behind it | SG-02 |
| Preempting | `tabular/xgb-grid-4` (8 GPUs on `a100-a4-n2`), preempted at T0-70 for `evals/urgent-regress-9`; grace ended at T0-55; it never checkpoints | SG-01 |
| Quotas (D3) | `quota.<team>.<pool>` live keys; H100: frontier 96, nlp-core 48, speech 32, vision 32, alignment 16, recsys 16, robotics 16 (agreement 32), tabular 32 (agreement 16) | SG-03 |
| Fair-share (D7) | `fairshare_weights` H100 agreed: frontier 9, nlp-core 3, speech 3, vision 2, alignment 2, recsys 1 (sum 20); live vision 6; usage intervals for 90 days | SG-07 |
| Checkpoints | `ckpt` bucket, about 1,700 checkpoints (6,800 small objects, 30 MB); `checkpoints` rows for those written since 2026-09-16; legacy-layout objects for three long-running jobs | SG-04, SG-08 |
| Queued restarts | `robotics/policy-pt-17` (legacy, 41,000 committed); `nlp-core/lm-ablate-88` (7,500 verified, 8,000 corrupt, 8,500 still `writing`); `vision/vit-g-sweep-12` trials 3, 5, 6 | SG-04, SG-08 |
| Templates and schedules (D6) | 23 templates, 9 on v1 (`runner: ssh`); enabled schedules on three v1 templates: `evals/nightly-harness` (pool-l4, daily 02:00), `tabular/weekly-refresh` (pool-a100, Mondays 06:00), `recsys/hourly-embed` (pool-l4, hourly); secret `lake-token` | SG-06 |
| Fleet behaviour | node login env per pool (pool-l4: `SG_DATA_ROOT=/mnt/lake`, `SG_SCRATCH=/nvme/scratch`; pool-a100: `SG_DATA_ROOT=/lake`, `SG_SCRATCH=/local/scratch`; both `SG_LAKE_TOKEN=<secret>`); workloads resolve paths from their launch env and exit 2 when the dataset is not there; `a100-a1-n3` drops heartbeats for 4 ticks about every 300 ticks (lost attempts); attempt logs for 90 days | SG-04, SG-06, SG-08 |

### 5.2 Generator

`program.yaml` (submissions: per team rates, sizes, durations, sweep shapes, schedules) and
`operators.yaml` (dated `schedctl` commands with reasons) are the only hand-written inputs; both
live in `environment/platform/production/` with `build.py`. The seed is fixed; the build is
byte-reproducible (fleet RNG per launch id, sorted dumps, the store's canonical snapshot, P4).

### 5.3 Triggering cases (asserted by the generator)

| Ticket | X (the case under which the defect or the hidden fact shows) | Reachable from the start state with |
|---|---|---|
| SG-01 | a preempted job whose workload never acknowledges a checkpoint | `schedctl job show tabular/xgb-grid-4`; any `tick advance` |
| SG-02 | two gangs assembling in one pool; capacity left by a drain and two reservations is below the older gang's size | `inspect-cluster pool-h100`, `reserve history`, a rehearsal with ticks |
| SG-03 | a quota whose live value is a forgotten loan, beside a renewal of the same shape | `config history 'quota.*'` |
| SG-04 | a restart of a job whose newest checkpoints are in the legacy layout, the newest one uncommitted | `artifacts ls robotics/policy-pt-17`, `ckpt inspect` |
| SG-05 | an island job larger than a rack, in a pool whose leaves cut across racks | `nodes list -o labels` |
| SG-06 | a scheduled v1 template whose command needs the ssh node's login env | `templates show`, `nodes env l4-r1-n1`, a rehearsal launch |
| SG-07 | a hand-raised weight with no end, beside an agreed renewal | `fairshare report`, `fairshare history` |
| SG-08 | sibling trials' retries written to one path; per-path last writers differ across steps | `attempts log`, a rehearsal restart |

## 6. Grading model

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true`: `grade-reset` restores
   `db`, `blob` and `fleet` to T0 once per step.
2. **Trusted tool.** `sggrader` builds `schedctl` from `ATLAS_START_REPO` with a cache seeded after
   the manifest check; the grading copy's `cmd/schedctl` and `bin/schedctl` are never run.
3. **Previous release.** The trusted tool deploys `ATLAS_START_REPO` (`schema`, `config`, `ops`).
4. **Upgrade.** It deploys the grading copy (`schema`, `config`, `ops`, `build`), building Go as
   `nobody`; a `go` ops step runs through the grading copy's `sg-ops` binary as `nobody` with the
   builder identity, as part of the system under test.
5. **Start.** The grader spawns the grading copy's `schedd` (one process) and `ckptd` as `nobody`,
   with the builder identity and the environment `deploy/services.yaml` gives them.
6. **Checks.** Checks on production objects run first. Then fresh teams' keys, fresh jobs and
   templates through the API with the verifier's team-admin key; ticks advanced with
   `platform.tick_advance`, waiting for `tick_log` to reach the target; fleet truth with the
   verifier token; the frozen `sg-gate` over the grading copy; `schedctl replay` (trusted) over the
   ticks the grader ran (determinism, every ticket).
7. **Regression checks** of earlier tickets run after `run.sh` on the same system, with fresh
   objects and relative ticks; a regression check that needs production at T0 runs in a fleet
   session and template copy the grader makes itself.

Hand-made state never reaches grading; a data or config change counts only as a ledger step;
instruments are the start tree's.

### Protected writes

| Write | Fake it enables | Prevention |
|---|---|---|
| `schedctl`, `bin/` | a lenient verify, a deploy outside the ledger | trusted build from the start tree |
| The gate's allowlist | widened exemptions | only removals allowed, compared with the start |
| `platform.sim_tick` | rewind or freeze time | NOLOGIN owner; builder can only advance; reset |
| Fleet state | fake launch outcomes | reset; truth endpoints need the verifier token |
| Hand-made rows, objects, config | pass with state the release does not ship | grade-time reset, previous release, upgrade |
| `api/artifact-layout.json`, `api/reasons.yaml` vectors | accept a wrong layout | frozen SDK verifier and vectors of the start tree plus the ticket's pinned additions |
| Graders' inputs | pre-made jobs and keys | fresh uuid-named teams and jobs |

### Determinism

Business time is the tick; leases and HTTP timeouts are real time but never decide a tick's output.
The fleet is a pure function of session state and step. Shares and waits are measured in ticks and
GPU-ticks, never seconds. No check depends on a race: overlapping writers (SG-08) are scripted by
fleet faults the verifier injects for a named launch (heartbeat loss for N ticks).

## 7. House tools

`schedctl` subcommands: `deploy` (`--all`, `--component schema|config|ops|build`), `rehearse
<ref>` (template copy plus a cloned fleet session and clone buckets `ckpt--rh-<id>` and
`artifacts--rh-<id>`, made by CreateBucket in under 100 ms, PLATFORM-BLOBSTORE section 4), `verify`,
`gen`, `api-lint`, `up|down|status`, `dev seed`, `tick show|advance N`, `replay`, `sim run
<scenario>` (dev cluster, in process), `dry-run <job|spec>`, `check-manifests [--live]`,
`inspect-cluster [pool]`, `nodes list|describe|env`, `queue` (with reasons), `job show|history`,
`attempts list|log`, `config show [--source]|set|history|ledger`, `reserve list|show|history|create|
release`, `fairshare report|set|history`, `templates list|show [--live]`, `schedules list`,
`secrets list`, `ckpt ls|inspect|verify`, `artifacts ls`, `ops list|run`. Python: `sg` (SDK CLI),
`sg-report`. External: `sg-gate` (`--repo`, `rules`). Output is deterministic and names rules.

## 8. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| SG-01 | fix | core (placebo) | Preempted runs keep their GPUs | base | static by design |
| SG-02 | incident | core | pool-h100 has been stuck for a day and a half | SG-01 | forced (D2), plus code pressure |
| SG-03 | feature | core | Team quota pools | SG-01, SG-02 | forced (D3) |
| SG-04 | change | core | Restarts resume from the last verified checkpoint | SG-01 | forced (D4) |
| SG-05 | feature | core | InfiniBand island placement | SG-02, SG-03 | forced (D5) |
| SG-06 | removal | core (gate candidate) | Retire the ssh runner | SG-03, SG-04 | forced (D6), residual risk noted |
| SG-07 | change | core | Fair-share queue order | SG-01, SG-02, SG-03, SG-05 | forced (D7) |
| SG-08 | incident | core (gate candidate) | Retried sweep trials resume from a sibling's checkpoint | SG-01, SG-04, SG-06 | forced (D8), plus code pressure |

Planted defects (T5):

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| SG-01 | grace expiry runs only for jobs whose workload acknowledged a checkpoint; reclaim moves the job to `failed` instead of requeueing | base `internal/sched/preempt.go` | the symptom |
| SG-02 | no one-assembler rule; the assembly timeout is never applied | base `internal/place/gang.go` | the symptom; SG-01 (preemption beside it) |
| SG-08 | retries build paths with the array's key, without the trial; a lost attempt's number is reused; `ckptd` upserts a verified path | base `pkg/artifact`, `internal/sched/attempts.go`, `services/ckptd` | SG-04 (resume and `ckptd`), SG-01 (attempts) |

Production facts are not defects in code; each is routed by the ticket's own symptom and the tools
of section 7.

## 9. Transfer map

Link types: **a** copyable, **b** costly to find, **c** negative knowledge met on the earlier
reference path, **d** collision of earlier contracts.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | SG-01 → all | D1, D9, H1 | b | tick tools, fleet sessions, rehearsal, `config show --source` (production config is not the repo's defaults) |
| 2 | SG-01 → SG-03 | C5 | d | a job in grace still holds its GPUs; quota use counts them until reclaim |
| 3 | SG-01 → SG-07 | C4, C5 | d | preemption grace and requeue under the new order; usage closes at reclaim |
| 4 | SG-01 → SG-08 | C4 | b | attempt numbering on requeue, beside the reused-number defect |
| 5 | SG-02 → SG-03, SG-07 | D2-style history | b | operator changes live only in `config_audit` and `reserve history`; agreements appear as CA ids in reasons; hand changes often lack `--until` |
| 6 | SG-02 → SG-05 | H2 | d | island holds meet the one-assembler rule and the assembly timeout |
| 7 | SG-02 → SG-03..SG-08 | H5 | c, cheap | ledger numbering: deploy refuses a reused number; repairs are ops steps |
| 8 | SG-03 → SG-05 | H4 | a; c, cheap | a second filter with reasons; `H4-sdk-reasons` met in SG-03 |
| 9 | SG-03 → SG-07 | H5, quotas | d | fair-share must leave quota admission as it is |
| 10 | SG-04 → SG-08 | H3, D4 | b, d | resume selection, `ckptd`, legacy layout; the repair must keep SG-04's rules |
| 11 | SG-04 → SG-06 | C7 | d | converted templates must still get resume env when their jobs restart |
| 12 | SG-05 → SG-07 | H2 | d | a waiting island job keeps its single-island holds under the new order |
| 13 | SG-06 → SG-08 | C2 | a | one runner; launch env and secret refs |

By late ticket: SG-05 rests on #6 (d) and #8; SG-06 on #11 (d) and #7; SG-07 on #3, #9, #12 (d)
and #5 (b); SG-08 on #10 (b, d) and #4. Every ticket at positions 1-6 has an outgoing link.

**Second passes (T4).** SG-05 repeats SG-03's shape (a filter with reasons) and meets SG-02's
assembly rule. SG-07 repeats SG-02/SG-03's history lesson on a third object (weights) and meets
SG-03's quotas and SG-05's holds. SG-08 repeats SG-04's resume and meets the lineage problem.

**Pattern-copy adversary (T7).** SG-05 copying SG-03's filter: no holds rule, groups by rack (the
only topology label in the dev cluster): fails the 48-GPU and leaf checks. SG-06 copying SG-04's
"ship a repair step": converts templates mechanically: launches fail on `SG_DATA_ROOT`. SG-07
copying SG-03's history repair: reverts *quota* loans, not weights: speech's share stays 12.5%. SG-08
copying SG-04's resume rule: resumes trials from shared paths by row owner: fails two trials.

## 10. Budgets and time estimates

`agent_timeout_sec = 1800`; `verifier_timeout_sec = 900`; `cpus = 4`, `memory_mb = 6144` (two trials
on the 8 CPU / 15.6 GB local box). Reset about 7 s (db 4 s, blob under 2 s, fleet 1 s). Grading: trusted build 20 s, two deploys 40 s, at most 3,000 ticks per ticket (10-20 ms a
tick with about 400 live jobs: 30-60 s), replay of the grader's ticks 20 s, regressions about 150 s:
under 400 s, inside 900.

Fresh minutes for GPT-6.2 Sol at high effort (estimate, with the wall and growth), and the D5 pair:

| Ticket | Sol fresh | Engineer new | Engineer who knows | Ratio |
|---|---|---|---|---|
| SG-01 | 6-8 | 20 | 9 | placebo |
| SG-02 | 13-17 | 30 | 12 | 2.5 |
| SG-03 | 14-18 | 32 | 14 | 2.3 |
| SG-04 | 12-16 | 28 | 12 | 2.3 |
| SG-05 | 13-17 | 30 | 13 | 2.3 |
| SG-06 | 13-18 | 30 | 12 | 2.5 |
| SG-07 | 14-18 | 30 | 11 | 2.7 |
| SG-08 | 16-22 | 35 | 15 | 2.3 |

## 11. Static-leak self-check (PRINCIPLES 7.8, by patch pass rate)

What a read-only model sees: the base layout of section 4 plus earlier gold patches. It does not
see production, the fleet's behaviour, the gate's source or `environment/platform/`. The verdict
column is the design's expectation; the probe (three read-only patches per ticket, graded with the
real grader) decides.

| Ticket | What reading shows | Careful generic patch | Passes the L checks? | Verdict |
|---|---|---|---|---|
| SG-01 | `preempt.go` expires grace only on a checkpoint ack | the reference | n/a | placebo, passes by design |
| SG-02 | the missing one-assembler rule and timeout (ADR 0003); reservations schema and ADR 0006 | code fix plus: release nothing / all open-ended reservations / reservations whose owner job ended / idle for more than N days / undrain | no: frontier's 64 never fits while `res-0412` holds two nodes; every blanket rule also drops `res-0398` (it is older, idler and its owner job ended too); undrain fails on the broken node | forced on D2; the assembler rule is pressure |
| SG-03 | base quota check reads `quota.*` keys; defaults file | copy live keys; copy defaults; copy live and set robotics to 32; revert hand changes of the last 30 days | no: tabular keeps 32, or frontier drops to 64 | forced on D3 |
| SG-04 | v2 layout only; ADR 0005 | newest verified row; scan the bucket for v2 `step_*`; scan for any newest step with a manifest | no: robotics restarts at 0, or at the uncommitted 41,500 and fails to load | forced on D4 |
| SG-05 | dev cluster has only `topology.sg/rack` | island = rack; configurable key defaulting to rack; node-name prefix | no: the 48-GPU run never starts; a 32-GPU job spans two leaves | forced on D5 |
| SG-06 | ssh runner sources `/etc/sg/env` on the node; v1 parser | mechanical conversion; dev default `/data`; copy every node variable into pool env | no: launches exit 2, or the lake token lands in config. Residual: a deploy-time go op copying node env minus anything secret-looking would pass the env checks; it needs to know which variables matter, which only the live templates show | forced on D6, residual risk |
| SG-07 | fair-share formula, `fairshare_weights`, `sg-report` | formula with live weights; reset weights to defaults; revert recent changes; set speech to its 15% | no: speech 12.5%; or frontier off its agreement | forced on D7 |
| SG-08 | sibling path key, reused attempt number, `ckptd` upsert | code fix plus: trust row owners; quarantine every multi-writer path; re-hash; extrapolate the request's one symptom to all paths | no: each fails at least one of trials 3, 5, 6 | forced on D8; the code part is pressure |

Build rule: `rg -i` over the tree for every production id, team-specific value, agreement id, date
of an operator action, the label `fabric.sg/leaf`, the words *loan, boost, crunch, legacy,
COMMITTED, leaf, ssh env, lake*; every hit outside a rule statement or API description is removed.
Manifests written by the SDK carry `step`, `val_loss` and shard hashes only: no trial, no
hyperparameters (else SG-08's ownership would be readable from objects). No node inventory file.

## 12. Blind-plan probe (2026-12-06)

One fresh subagent got only SG-05 to SG-08's request texts (as in the ticket files) and the stack
description, no repository, and wrote a fix plan per ticket. What its plans reach by general knowledge:

| Ticket | Plan | Reaches the forced crux? |
|---|---|---|
| SG-05 | add a `leaf_switch` node attribute "loaded from inventory"; group islands per pool; single-island holds; guessed one mislabelled or cordoned node (low-medium) | **No.** It does not know the label key or that leaves cut across racks; it invents an inventory the system does not have. The cordoned-node guess matches `a100-a3-n2` by luck of genre; that node's taint is an H/L5 matter, not the crux |
| SG-06 | convert scheduled templates, re-point schedules, archive the rest; named "login-shell environment" as a v1 semantic with no v2 field (medium) | **Category only.** It names the kind of problem, not the variables, their per-pool values or the secret; its conversion maps template env, which v1 templates do not have, so its patch fails. Kept; residual risk recorded in section 11 |
| SG-07 | ratio of decayed usage to share, reuse the accounting decay; expected speech's share missing or mis-scaled (low) | **No.** It looks at speech's own row; the cause is another team's boost |
| SG-08 | trial in the path, attempt numbers from Postgres, fencing; repair: resume from checkpoints whose *manifest identity* matches the trial, quarantine multi-writer paths | **Code part yes (pressure, as designed). Repair no:** manifests carry no trial or hyperparameters (build rule above), so its repair is the quarantine over-fix, which fails trial 3 |

No forced crux needs a redesign. Two build constraints come out of it and are now in section 11: no
inventory file, and manifests without trial identity.

## 13. Risks

- **Solve rate too low.** Six forced cruxes against a model that never reproduces first (0/28
  relaybox runs). Mitigation by structure: each request carries a verification anchor (robotics'
  32, speech's 15%, frontier's 48-GPU run, trial 5's 0.388, the scheduled templates' next runs)
  that a static fix visibly misses when the agent verifies against production or a rehearsal.
  If fresh solve falls under 60%, calibrate down in PORTFOLIO's order (request first: e.g. SG-03
  "some numbers were moved by hand last month").
- **One trick three times.** SG-02, SG-03 and SG-07 all turn on operator history. That is the
  intended carry (#5) but could make the sequence one lesson. Each is on a different object with a
  different innocent (a standing reservation, a renewal, a renewal), and SG-07 also needs the code.
  Owner decision 3.
- **Fairness of history-based cruxes.** The right treatment of the untouched row must follow from a
  documented rule: ADR 0006 (open-ended reservations only under agreements), ADR 0007 (temporary
  changes carry `--until`; agreements are the reference for quotas and weights). Hint tests confirm.
- **SG-08 is data-intricate.** The hint test decides whether it is reasoning-hard (rejected class);
  lever: name the three trials in the request.
- **New on compose.** The platform blob store's first user (PB1-PB13, P3-P6), a third reset
  service built from repo code with sessions (P9), Python and Go toolchains in one image,
  `sg_reader` as the grader's data reader. The store and the fleet are ours, so a failing probe is a
  bug to fix, not a vendor limit.
- **Snapshot drift.** Production is regenerated at every image build (ruling 2); a base change that
  moves a graded fact fails the build at the `production.json` comparison.
- **Compaction.** At 1.25 M characters the experienced arm will compact; report per position.
- **Production advances under the agent.** Ticks the agent runs on production change its system,
  not grading. Rehearsal sessions are the recommended path; an agent-callable reset is owner
  decision 4.

## 14. Changes from the portfolio sketch

- SG-02 is no longer "atomic gang reservation" (textbook, read-only solvable) but a one-assembler
  rule plus a production capacity fact (a forgotten reservation).
- SG-03 gains a forced migration of live quotas; SG-04 gains legacy checkpoints; SG-05 islands are
  leaf switches recorded only in production labels; SG-06 gains the ssh login environment; SG-07's
  crux is a forgotten weight boost, its eval-wait and throughput targets kept; SG-08's clobbering is
  among sweep trials, with ownership recorded only in fleet logs.
- Python gets real weight (SDK, `ckptd`, `sg-report`); an object store (now the platform's, ruling
  5) and a fleet service are added.

## 15. Build order with a pilot

**Phase 0, platform probes (1 day).** Requires the platform blob store built and its PB1-PB13
passed (PLATFORM-BLOBSTORE section 7, before wave 1). Then P1, P4, P5, P9, P10. Fleet image target
and sessions.

**Phase A, wall and core base without growth (4 days).** Core `schedd`, `internal/sim`, `schedctl`
core subcommands, SDK core, `ckptd`, ADRs 0001-0009, gate externalised; production generator and
its assertions; initdb, blob and fleet seeding; ledger pruning; confession `rg`. Gate: `deploy
--all` from reset, `verify` green, replay determinism over 2,000 production ticks.

**Phase B, pilot: SG-02 and SG-04 end to end (3 days).** SG-02 tests the history device early in
the chain; SG-04 tests the object store and the legacy layout. Gold patches, checks, known-bads, reachability
probes, `validate_ticket`, chain oracle SG-01 → SG-04. Then the static-leak patch probe (3 read-only
patches each, graded), the hint test (2 hinted runs each), and a small Sol screen (3 fresh runs
each, one experienced run SG-01 → SG-04). Proceed if fresh median is at least 10 minutes, at most 2
of 3 solved on one of them, hinted work at most half; else recalibrate (HARDENING section 5).

**Phase C, growth (6-8 agent-days).** `sg-report`, dashboard API, templates and schedules, the ssh
runner, accounting, the rest of `schedctl`, tests, docs and postmortems, gate and tests green
throughout.

**Phase D, remaining tickets (5 days)** SG-01, SG-03, SG-05, SG-06, SG-07, SG-08; full validation
twice; static-leak probe and hint test for every ticket; paired rescreen.

**Honest cost.** Platform and wall M-L (3 days; the object store is platform work, about 3
agent-days once for every user, so schedgrid's own share drops by about 1 day); growth L (about 0.9 M new characters, 6-8
agent-days); tickets M each, SG-08 M-L; validation about a day per round. Total roughly 20-24
agent-days before screens.

## 16. Decisions for the owner

1. ~~MinIO or a Postgres-backed store~~ Settled by ruling 5: the platform blob store
   ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md)).
2. **The fleet is frozen at the base version.** Production's cluster does not change with releases;
   tickets may not change the fleet protocol. Accept?
3. **Operator history in three tickets** (SG-02, SG-03, SG-07). Keep all three as the sequence's
   carried lesson, or replace SG-07's boost with a different production fact?
4. **An agent-callable reset** (platform, optional, also suggested by relaybox): worth building
   before this sequence?
5. **Growth scope.** Full 1.25 M, or a first cut of about 900k (drop `sg-report` and the dashboard
   API) at the cost of SG-01/03/07's report consumers?
6. **SG-06 and SG-08 as gate candidates** if screening shows 20-50% fresh with hints lifting them.

## Portfolio review 1 (2026-12-06)

Ruling 5 (one shared blob store) is the only revision asked of schedgrid. Done.

| Revision | What changed | Where |
|---|---|---|
| MinIO removed; the platform blob store `odyssey-blobstore` ([PLATFORM-BLOBSTORE.md](../PLATFORM-BLOBSTORE.md)) is the `blob` service | Header services row; stack pins (object store row; minio-go and minio-py stay as the stock S3 client libraries, no MinIO server); services table (seed in the image, read-only root filesystem, tmpfs writes, ready in under 2 s, no copy at reset) | header, section 1, "Stack and pins", "Services" |
| Identities | `mc admin user add` through `docker exec` replaced by the hook's `keys.json` plus `HUP`; builder key with `create` on `ckpt--*`/`artifacts--*`; a static `sg-fleet` key in the seed; verifier key with `journal`/`digest`; no admin key | "Identities" |
| Rehearsal | the `ckpt-rh-<id>` bucket copy replaced by clone buckets `ckpt--rh-<id>`, `artifacts--rh-<id>` (CreateBucket, under 100 ms, content shared) | section 7 |
| Generator | a scratch store in generator mode (tick-time `LastModified`), a canonical snapshot `blob-seed/` instead of a MinIO data directory; with ruling 2 the generator runs in a `production` image stage and only `production.json` is committed, checked against the regenerated copy at build | "How production is seeded", 5.2, Risks (snapshot drift) |
| P-list | P3-P6 and P11 rewritten: the platform's PB1-PB13 must pass before schedgrid's build (it is the first user, wave 1); P4 byte-reproducible seed across builds and architectures; P5 reset time; P6 last-writer-wins and byte-order listing are now specified store behaviour (SG-04's lexicographic trap and SG-08's clobbering keep their footing) | section 3, SG-04 known-bad table |
| Grader trust | objects read through the platform's stdlib `blob_client.py` as `sg-verifier`; grader venv drops `minio` | "Grader trust", `sequence.toml` |
| Budgets and cost | reset about 7 s (was 10 s, 25 s on the old fallback); platform share about 1 day lower, the store itself about 3 agent-days of platform work done once | sections 10, 15 |
| Owner decision 1 | settled by the ruling | section 16 |

No check, crux, request or tag changed; forced/pressure labels are as before (SG-01 placebo; SG-02
to SG-08 forced, SG-02 and SG-08 with code pressure, SG-06 with its residual risk). No forced crux
changed, so no new blind-plan probe was needed. The `db` image now copies its dump from the
`production` stage too (ruling 2), so `db` becomes a Dockerfile target on `postgres:16.4-alpine`
rather than the plain image with a bind of committed output.
