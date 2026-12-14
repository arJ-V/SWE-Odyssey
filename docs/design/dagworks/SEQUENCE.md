# dagworks

<!-- sequence: dagworks | ticket prefix: DW | tool: dagctl -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written under hardening
version 2 (HARDENING.md section 7, including the 2026-12-06 rule that every forced crux must defeat
the generic over-fix) and PRINCIPLES 6-7 as amended on 2026-12-05. This is the first sequence whose
production state is an orchestrator's own history: Dagster's run, event and cursor storage is
restored behind the wall at every reset (section 2.5, platform fact P1).

| | |
|---|---|
| Sequence id | `dagworks` |
| Ticket prefix | `DW` |
| Tool | `dagctl` (Python, in the repository, `bin/dagctl`), beside the external gate `dag-gate` |
| Domain | data engineering (orchestration) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); `reset = ["dagdb", "upstream"]`; one never-reset helper, `platform-data` |
| Services | `dagdb`: Postgres 16.6 holding Dagster's instance storage and the platform clock, restored from a production dump at every start; `upstream`: the hidden peers service (shop export, partner portal, web tracker and its archive, ad network API, FX API, pager, finance inbox, the company's lake archive); `platform-data`: fills read-only volumes at start |
| App processes | none long-running. Every Dagster evaluation (sensor and schedule ticks, backfills, run retries, runs) happens inside `dagctl` at the platform clock; production ran `dagster-daemon`, the trial replaces it with `dagctl tick` (section 2.1) |
| Language | Python 3.12, Dagster 1.11 with dagster-postgres, DuckDB |
| Time budget | 1800 s per ticket; verifier 900 s |

## 1. The system

The data team of **Brightwater Goods**, an invented online marketplace for home and garden goods
that sells its own stock and stock from about twenty partner sellers, runs `dagworks`: one Dagster
code location of about 70 assets that loads the company's sources into a DuckDB warehouse and
builds the marts finance, merchandising and marketing read.

- **Sources** (all behind the `upstream` service): the storefront's daily order export, the partner
  portal (a partner registry and one stock feed per partner), the web tracker's clickstream (an
  hourly hot store and, after a week, the tracker team's archive), the ad network's spend API, an
  FX rate API. Outbound: finance's ledger inbox and the pager.
- **Assets.** `raw/*` loaders (daily, hourly, and from DW-04 day-by-partner), `stg/*` cleaning,
  `marts/*` (daily, weekly, monthly), `exports/*` to external parties, `ref/*` reference data.
  Partitions use house definitions with fixed key formats; the `partners` dynamic partitions
  definition holds one key per onboarded partner.
- **Automation.** Schedules (orders at 02:00, ads at 03:00, the nightly marts job at 04:00, weekly
  and monthly marts), sensors (the hourly clickstream loader, the sessions rollup, partner
  onboarding, catalog snapshots, the late-data pager, the run-failure pager), backfills launched
  by analysts, op retry policies.
- **Warehouse.** One DuckDB file. The house IO manager replaces exactly a run's partitions and
  never truncates a partitioned table. Raw loaders archive what they fetched to the company's lake
  archive, keyed by run, attempt and page.
- **Around it.** Asset checks, an asset registry with owners and consumers, the ops ledger for
  repairs (numbered steps of registered kinds), rehearsal clones of production, observability
  through `dagctl`.

The chain retires the cron box, makes the orders load wait for the shop to settle the day, repairs a
backfill that emptied later days, adds partner stock per partner and day, makes every load safe to
retry, replaces the late-data pager with freshness SLAs, adds product views from the hourly clicks,
and ends with three days of sessions that vanished while every run was green. The late tickets turn
on what the earlier ones made the agent learn about this system and this production: how the
orchestrator's history is read (runs, materializations, cursors, backfills), how repairs ship as
ops steps and backfills, what each upstream keeps and for how long, how partitions map across
granularities, which consumers sit downstream of each asset, and which production rows a blanket
repair must not touch.

**How this differs from duckhouse and cdcbridge.** duckhouse is a dbt project: its difficulty is
what vendor files contain and how SQL models treat them, with builds as the only orchestration.
cdcbridge is a streaming applier: LSNs, slots, replica identity, masking. dagworks is about the
orchestrator: when a run happens (sensors, schedules, completion signals, clocks), which partitions
a run touches (key formats, multi-partitions, partition mappings, single-run versus per-partition
backfills), what happens on failure (op retries, run re-execution, cursors that advance past
errors), and what the orchestrator's own history says about production (materialization metadata,
backfill records, tick history). No ticket's crux is a SQL modelling question; marts are consumers
(L5), not the work.

### 1.1 Stack and pins

| Item | Pin | Notes |
|---|---|---|
| Python | 3.12.8, from `python:3.12.8-slim-bookworm@sha256:<digest>` | one interpreter for the agent's venv and the grader's |
| Dagster | `dagster` 1.11.x and `dagster-postgres` 0.27.x, the exact patch fixed in phase A (newest release at least two weeks old at build) and locked in `uv.lock` with hashes | the production snapshot is written by this exact version; any upgrade regenerates production (section 2.5). Dagster's internal daemon and time functions are used by `dagctl tick` (P2, P3), so the patch is pinned, never a range |
| DuckDB | `duckdb` 1.5.5 (Python wheel) | the same version duckhouse uses; graders read the warehouse with their own copy |
| Other runtime | `httpx` 0.28.1, `click` 8.1.8, `PyYAML` 6.0.2, `psycopg[binary]` 3.2.x (for the platform clock and `dagctl` inspection), `pydantic` as Dagster pins it | all from the lock |
| Tests | `pytest` 8.3.x, `pytest-xdist` | unit and integration tests on scratch DuckDB files and Dagster's ephemeral instance; no network |
| Env manager | `uv` 0.5.x, offline: `UV_OFFLINE=1`, wheelhouse at `/opt/wheels` | the agent's venv `/opt/dagworks-venv`; a byte copy for graders in `/opt/dag-grader/venv` (manifest-checked) |
| Postgres | 16.6, alpine variant (the credentials hook needs `sh`) | `fsync=off`, `full_page_writes=off`, `synchronous_commit=off` (tmpfs) |

Login-shell `PATH`: Debian's `/etc/profile` resets `PATH`, so the image writes
`/etc/profile.d/10-dagworks.sh` (venv `bin` first, `DAGSTER_HOME=/app/.dag/home`,
`UV_OFFLINE=1`) and links `dagctl`, `python`, `pytest` and `dagster` into `/usr/local/bin`.
`bin/dagctl` has the shebang `#!/opt/dagworks-venv/bin/python3` (duckhouse's shebang lesson). P16
proves `bash -lc 'dagctl --help'`.

## 2. The platform

### 2.1 Services and what runs where

| Piece | What |
|---|---|
| `dagdb` | Postgres 16.6, built from the sequence's Dockerfile target `dagdb` (`FROM postgres:16.6-alpine@sha256:...`, plus the production dump and initdb scripts from the `production` build stage). Data directory on tmpfs. At every start initdb restores production (2.3). Databases: `dagster` (the live instance), `dagster_production` (template, `datallowconn = false`), rehearsal clones `dagster_rh_<name>`. Each database has schema `platform` (the clock) and schema `ops` (the ops ledger). Healthcheck: `pg_isready` plus `SELECT 1 FROM platform.clock` in `dagster` |
| `upstream` | The peers service, built from Dockerfile target `upstream` (`python:3.12.8-alpine`, a small aiohttp server in `environment/platform/upstream/`). Content: a read-only copy of the generated production world (`/srv/upstream/production/`, about 120 MB) baked into the image. Mutable state (pager incidents, finance receipts, lake archive writes, control injections) on tmpfs, keyed by environment. It reads the platform clock of the environment named in the request (`X-Dag-Env: dagster` or `dagster_rh_<name>`) from `dagdb` as role `upstream_clock` (SELECT on `platform.clock` only) and serves only what has "arrived" by that time. Healthcheck: `GET /healthz` |
| `platform-data` | `network_mode: none`. Copies from its image `/srv/dagworks-production/warehouse.duckdb` (the production warehouse, about 350 MB) and `/opt/dag-grader/` (grader venv, frozen gate, grader tools, manifest) into named volumes that `main` mounts read-only, then reports healthy. Never reset: nothing in a trial writes them |
| `main` | The agent's shell; the venv; the repository at `/app`; `dagctl` runs here. The live warehouse is `/app/.dag/warehouse.duckdb` (git-ignored, so each step's tree rebuild removes it), copied from `/srv/dagworks-production/` by `dagctl deploy --component warehouse` when missing. `DAGSTER_HOME=/app/.dag/home` holds `dagster.yaml` (written by deploy from `deploy/dagster.yaml`) and local compute logs |
| `odyssey-controller` | Unchanged |

**Why no daemon.** `dagster-daemon` evaluates sensors and schedules on wall-clock intervals and
launches runs asynchronously; nothing about that is deterministic. Production ran it (the generator
in 2.5 reproduces its effects through the same code path). In the trial, `dagctl tick` performs one
iteration of each daemon duty, synchronously, at the platform clock: the scheduler, every sensor
whose minimum interval has elapsed, the backfill daemon, run-retry re-execution, and the run queue.
Runs execute in process (`in_process_executor`), so a tick returns when its runs have finished.
`dagctl` freezes Dagster's notion of "now" to the platform clock for its whole process (P2), so
partition sets, cursors, tick and event timestamps all agree with the clock. The plain `dagster`
CLI is installed (an agent may use it) but runs at wall time; the docs say so, and nothing graded
depends on what it writes, because grading resets.

**The platform clock.** `platform.clock(now timestamptz)` in each database, owned by NOLOGIN role
`platform`; `platform.advance(interval)` (SECURITY DEFINER, forward only, at most 7 days per call)
and `platform.now()` are granted to the builder. Production stands at **2026-11-30T06:00Z**
(Monday). The `upstream` service uses the same clock per environment, so advancing a rehearsal's
clock makes files "arrive" in that rehearsal only.

### 2.2 Identities and what the agent may change

The credentials hook (`environment/platform/credentials`) sets passwords in `dagdb` with `docker
exec ... psql` over the local socket, writes tokens into `upstream` with `odyssey-service write
upstream /run/upstream/tokens.json` and `signal upstream HUP --wait-log 'tokens reloaded'`, and
writes the identity files.

| Identity | Rights | Who |
|---|---|---|
| `dag_builder` (Postgres) | LOGIN, CREATEDB; owns Dagster's storage tables in `dagster` and schema `ops`; EXECUTE `platform.advance`, `platform.now`; SELECT `platform.clock` | the agent; code under test during grading |
| `dag_reader` (Postgres) | LOGIN, `pg_read_all_data`, nothing else | graders, for reads of Dagster storage and `ops` (search_path pinned, `psql -X`; PLATFORMS: the verifier never runs builder code) |
| `upstream_clock` (Postgres) | SELECT on `platform.clock` in each database | the `upstream` service |
| builder token (`upstream`) | GET on sources; PUT under `lake/archive/`; POST pager events for routing key `dagworks`; GET dagworks' own incidents; PUT and GET finance ledgers for `dagworks` | the agent; code under test |
| verifier token (`upstream`) | everything, plus `/_control/` (script fresh days, hours and faults; read pager and finance truth, including incidents of other integrations) | graders only; revoked after grading |

Protected writes: the agent cannot change upstream content, cannot read other integrations' pager
incidents, and cannot reach `/_control/`. It can write Dagster's storage and the warehouse (they are
the system it runs); grading never trusts what the agent left there (2.4).

### 2.3 Reset

- **`dagdb`** restarts on tmpfs; initdb runs `00-roles.sql`, then `20-production.sh`, which
  `pg_restore -j 4`s `production.dump` into `dagster_production`, marks it a template with
  `datallowconn = false`, and creates `dagster` from it with `CREATE DATABASE ... TEMPLATE ...
  STRATEGY FILE_COPY` (workdock's review: PG 15+ defaults to WAL_LOG). Every restart is a restore
  of production: every run, event, materialization, cursor, tick, backfill record, dynamic
  partition and ops ledger row, and the clock at T0. P1 and P17 measure it.
- **`upstream`** restarts with empty tmpfs state, then loads its production state files (open
  incidents, finance receipts, lake archive objects written before T0) from the image.
- **The warehouse** lives in the working tree; setup's tree rebuild removes it and setup's
  `dagctl deploy --all` copies production's file again.
- **Rehearsals.** `dagctl rehearse new <name>` creates `dagster_rh_<name>` from
  `dagster_production` (P19), copies the production warehouse to `.dag/rehearse/<name>/`, and
  deploys the working tree into it. Every `dagctl` command takes `--env rh:<name>`. A rehearsal has
  its own clock, its own upstream view and its own pager and finance state, so an agent can advance
  time, tick and watch files arrive without touching the live environment. This is the house's
  testing route for every ticket.
- **What the agent cannot undo** in the live environment: advancing the clock, and consuming
  upstream state (pager incidents opened, ledgers sent). Every fact stays visible afterwards
  (history is in the instance and in rehearsals). An agent-callable reset (decision 3) would let it
  start the live environment again.

### 2.4 Grader trust

Graders take every house fact from the start state, never from the agent's tree, and never run code
the agent can modify outside `nobody`.

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true`: `dagdb` and `upstream`
   are restored to production before grading.
2. **Integrity.** `/opt/dag-grader/` (venv, `dag-gate.pyz`, `dagrun.py`, `production/SHA256SUMS`)
   is checked against the manifest that ships in each step's `tests/`.
3. **Deploy.** The start tree's `dagctl deploy --all`, then the grading copy's, each as `nobody`
   with the builder identity, run by the grader venv's interpreter (`python -I`) with the tree on
   `PYTHONPATH` (the agent's venv is never used): an upgrade from the previous release, which is
   where the grading copy's ops steps (the agent's repairs) run.
4. **Driving the system.** Fresh scenarios use the grader's own driver, `dagrun.py` (uploaded with
   the tests after the agent's turn): as `nobody`, it freezes Dagster's time to the platform clock,
   loads `Definitions` from the grading copy, and runs Dagster's daemon iterations and
   `execute_job` directly. It never runs the agent's `dagctl tick` or tick driver. The agent's
   definitions run inside it as `nobody`; their effects are judged only through storage.
5. **Upstream.** Fresh days, hours and faults are scripted through `/_control/` with the verifier
   token (a grader account process; the token never reaches `nobody`). Expected values come from
   the generator's truth files copied into `tests/truth/` at compile time and from the grader's own
   computation over upstream truth.
6. **Reading Dagster storage.** As `dag_reader`, with the grader venv's `DagsterInstance` opened
   read-only on a `dag_reader` URL (P12), or raw SQL plus Dagster's serdes for event bodies.
7. **Reading the warehouse.** The grader copies the grading run's warehouse file into a grader
   account directory and opens it read-only with the venv's DuckDB, `enable_external_access =
   false`, `autoinstall_known_extensions = false`, and asserts `table_type = 'BASE TABLE'` where a
   check needs a table.
8. **The gate.** `/opt/dag-grader/dag-gate.pyz` run by the grader venv as a grader account over the
   grading copy, with `gate/allowlist.yaml` and `gate/deps.sum` from `ATLAS_START_REPO`.

Grader accounts (`[platform].accounts`): `daggrader` 2301 (gate, warehouse and storage reads,
upstream control).

### 2.5 How production is seeded behind the wall

Everything that already happened in production is produced outside `environment/repo`, by
`environment/platform/production/build.py`, at image build time in a Dockerfile stage `production`
that only the `dagdb`, `upstream` and `platform-data` images copy from. It runs **the base
repository's own code**:

1. Start a scratch Postgres and an `upstream` in generator mode; create the instance storage with
   the pinned Dagster (`DagsterInstance` on Postgres; schema at the pinned version).
2. Seed the warehouse with the pre-2026-06 history (orders since 2024-06, ads since 2025-01, FX,
   catalog) and record those partitions in Dagster as runless materializations tagged
   `dagworks/origin=migration-2026-06` (the team moved to Dagster then).
3. Drive simulated time from 2026-06-01 to 2026-11-30T06:00Z through the base's own tick driver:
   schedules, sensors, runs, op retries, the late-data and run-failure pagers. The upstream
   generator scripts what sources did: daily exports (including the late-settlement days),
   partner feeds, tracker hours (including the 2026-11-11 to 13 listing faults and the planned
   maintenance windows), ad network pages (including the faults that triggered retries), FX.
4. Script the operators: analysts' backfills (2026-09-17, 2026-10-08, 2026-11-26), onboarding and
   offboarding of partners in the portal, marketing ops' hand corrections of two ad spend days in
   SQL (2026-11-06), ops applying and pruning ops steps 0001-0037, tick retention.
5. Stop at T0; dump the instance (`pg_dump -Fc` of `dagster` with ownership by `dag_builder`),
   copy the warehouse file, write the upstream world and its state files, and the truth files for
   graders (section 4.2). sha256 of each.

Deterministic: `random.Random(20261130)`, every time from the simulated clock (Dagster's time
frozen as in P2), faults keyed to clock positions and request counts, no threads. Outputs are not
committed (size); `environment/platform/production/inputs.sha256` and `SHA256SUMS` are, and the
image build fails if a rebuild differs. Any change to the base's assets, sensors, IO manager or
migrations regenerates production (build order, section 13), because production is what that code
did. Build time about 45-70 minutes on 4 CPUs (about 6,500 runs), cached as a layer keyed on the
base tree's hash; lever: start detailed history at 2026-08-01.

## 3. Platform facts to probe

BUILD phase 1 writes `sequences/dagworks/testing/fact_probes/<id>.*` for each, run in a
trial-identical `main` against the pinned services. P1, P2, P3, P4, P12 and P17 go first: they
decide whether the design is buildable as written.

| ID | Fact | Used by | Probe | Fallback |
|---|---|---|---|---|
| P1 | **Instance storage restore.** A `pg_dump -Fc` of a dagster-postgres instance written by the pinned Dagster, restored by initdb into a template and copied to `dagster`, opens with `DagsterInstance` without any migration (`dagster instance migrate` reports nothing to do), and reads back runs, event logs, asset materializations with partitions and metadata, instigator state (sensor cursors, schedule status), ticks, bulk actions (backfills) and dynamic partitions identically on every restore | the wall; every ticket; every grader | Generate a small instance with each kind of record; restore three times; compare `get_run_records`, `get_event_records`, `get_instigator_state`, `get_backfills`, `get_dynamic_partitions` digests | Restore a physical `PGDATA` tarball instead (cdcbridge's P1 pattern; start command unpacks into tmpfs). If Dagster insists on a migration step, run `dagster instance migrate` in `20-production.sh` before the template is marked |
| P2 | **Time freeze.** Within one process, patching Dagster's clock (`dagster._time` functions, as Dagster's own `freeze_time` test utility does) to the platform clock makes `DailyPartitionsDefinition` and `HourlyPartitionsDefinition` partition sets, `build_sensor_context` and schedule evaluation, tick timestamps, run and event timestamps all follow it | `dagctl tick`, `materialize`, graders' `dagrun.py`, the generator | Freeze to three times; compare last partition keys, tick and event timestamps | `libfaketime` for `dagctl` processes only (`LD_PRELOAD` set by `bin/dagctl` for its child, never in main's environment; needs platform review, since `compile_atlas check` refuses `LD_PRELOAD` in main's environment) |
| P3 | **Daemon iterations, synchronously.** Dagster's sensor, scheduler, backfill and auto-reexecution iterations can be called once each, in process, with a workspace built from the code location, and complete their runs with the in-process run launcher and `in_process_executor`; results are identical across runs | `dagctl tick`, `dagrun.py`, generator | Iterate a toy location with a sensor, a schedule, a backfill and a retried run, twice; compare storage digests | A house tick driver over public APIs: `build_sensor_context` and `SensorResult`, `instance.update_instigator_state`, `create_tick`/`update_tick_and_cleanup`, `execute_job`, and a backfill loop over `PartitionBackfill` records; about 1,200 lines in `dagworks/platform/` |
| P4 | **Cursor persistence.** If a sensor's evaluation returns (a `SkipReason`, run requests, or nothing) after `context.update_cursor(x)`, `x` is stored; if the evaluation raises, the tick fails and the previous cursor is kept | DW-08's defect (the base updates the cursor in an `except` branch and returns); DW-02, DW-04, DW-06 sensors | Both cases on a toy sensor | None needed: if a raising tick also stored the cursor, DW-08's fix would have to retry inside the sensor; the reference adapts |
| P5 | **Multi-asset sensor cursors.** `multi_asset_sensor` with `advance_cursor` per asset key records the consumed materialization per asset; a materialization of an older partition that arrives after newer ones is still seen | sessions rollup, DW-07, DW-08 (restored hours arrive late) | Materialize hours out of order; check the sensor sees each | Rollup sensor keeps its own cursor (last event storage id) and queries `get_event_records` |
| P6 | **Op retries.** With `RetryPolicy(max_retries=3)` under `in_process_executor`, a failing op is re-run in the same run; `STEP_RESTARTED` events are recorded; side effects of a failed attempt persist; `handle_output` runs once, for the successful attempt | DW-05 | A loader that writes then raises once | None needed |
| P7 | **Backfill policies.** A single-run backfill (`BackfillPolicy.single_run()`) gives the IO manager `asset_partitions_time_window` spanning the range with an **exclusive** end and `asset_partition_keys` listing every key; a multi-run backfill gives one partition per run | DW-03 | Backfill daily, hourly, weekly assets both ways; record contexts | None needed |
| P8 | **Multi-partitions.** `MultiPartitionsDefinition({"date": daily, "partner": partners})` keys print as `2026-11-28|p-copperleaf` (dimensions in name order); `context.partition_key.keys_by_dimension` gives both; a dynamic dimension sees keys added at runtime | DW-04, DW-06 | Build, add a key, materialize | None needed |
| P9 | **Blocking checks.** An `@asset_check(blocking=True)` that fails stops the downstream asset in the same run and records the check result per partition; a later run of the downstream partition alone is not blocked by Dagster itself | DW-04 (the house sensor must not request the mart for a partition whose check failed) | Toy asset, check, mart | None needed |
| P10 | **Dynamic partitions.** Adding keys through the instance is visible to the next tick; deleting a key with materializations leaves its events in storage but drops it from partition sets | DW-04 (deletion is the known-bad) | Add, materialize, delete, list | None needed |
| P11 | **Runless events.** `instance.report_runless_asset_event(AssetMaterialization(...))` records a materialization with an empty run id and partition, readable like any other | generator (migration markers); DW-01 | Report, read back | Record as a run of a no-op job tagged `dagworks/origin` |
| P12 | **Read-only instance.** A `DagsterInstance` on a `dag_reader` URL reads runs, events, instigator state, backfills and dynamic partitions without attempting a write | graders | Open as `dag_reader`; read everything; `pg_stat_statements` shows no write | Raw SQL plus `dagster._serdes.deserialize_value` in `tests/atlas/dag_storage.py` |
| P13 | **DuckDB transactions.** One writer per file across processes (a second open fails with a lock error); `BEGIN; DELETE ...; INSERT ...; COMMIT` is atomic; a process killed mid-transaction leaves the file at the previous commit on reopen | DW-03, DW-05 (staging and swap) | Kill a writer mid-swap; reopen | None needed |
| P14 | **Times** (4 CPUs): `dagctl` start with Dagster imported and `Definitions` loaded under 3 s; one `tick` with no runs under 4 s; a daily partition run under 3 s; an hourly clicks run under 2 s; `pytest -q -n 4` under 90 s; `deploy --all` under 30 s | D3; budgets | Time each, three runs, both arches | Lazy imports in `dagctl` subcommands; `pytest -m "not slow"` default; fewer assets in `definitions.py` loaded per command |
| P15 | **Upstream visibility by clock and environment.** The `upstream` service reads the clock of the environment named in the header and serves exactly what has arrived; two environments at different clocks see different listings | the wall; rehearsals | Two clones, two clocks, compare listings | Upstream keeps its own clock per environment, advanced by `dagctl clock advance` through a builder-token call |
| P16 | **Login shell.** `bash -lc 'dagctl --help'`, `python`, `pytest` and `dagster` resolve to the venv | every ticket | Run each | None needed (shebang points at the venv) |
| P17 | **Restore time and size.** The production dump (about 6,500 runs, about 250k event rows, ticks after retention) restores with `pg_restore -j 4` and copies to `dagster` in under 45 s on tmpfs; resident memory of `dagdb` under 1 GB | reset budget; grade-reset | Time five restores | Detailed history from 2026-08-01 only; tick retention 3 days for skipped ticks |
| P18 | **Memory.** `dagdb`, `upstream`, a `dagctl` process with Dagster loaded (about 350 MB), `pytest -n 4` and DuckDB fit 6 GB | two trials on the 15.6 GB local box | `docker stats` during a full test run and a backfill | `memory_mb = 7168`; `pytest -n 2` |
| P19 | **Rehearsal clone.** `CREATE DATABASE dagster_rh_x TEMPLATE dagster_production STRATEGY FILE_COPY` under 5 s, as `dag_builder` (CREATEDB, owner of the template's objects) | rehearsals (testability) | Time it | `STRATEGY WAL_LOG`; measure |
| P20 | **Offline env.** `uv sync --offline --frozen` from the wheelhouse rebuilds the venv; adding a dependency fails offline and at the gate (`G7-deps`) | every ticket | Add a package offline | Vendor a local index directory |

## 4. The production world

### 4.1 Contents (platform time 2026-11-30T06:00Z, Monday)

Nothing in this table is in `environment/repo`. "Shown by" is how the running system shows it.
Names, ids and amounts are invented; the generator is seeded, so they are stable.

| Area | Contents | Shown by | Used by |
|---|---|---|---|
| Instance: runs | About 6,500 runs since 2026-06-01: daily orders, ads, FX (none: cron), marts, weekly and monthly marts, hourly clicks (24 a day), sessions rollups, partner onboarding, catalog snapshots; run tags (`dagster/partition`, `dagster/backfill`, `dagster/schedule_name`, `dagster/sensor_name`); `STEP_RESTARTED` events where ops retried | `dagctl runs list`, `runs show --events` | all |
| Instance: materializations | Every partition since 2024-06 for orders, 2025-01 for ads, 2025-03 for clicks; metadata on each (`row_count`, `source_files`, `source_manifest_sha256` for orders, `pages` for ads); runless migration markers before 2026-06 | `dagctl assets show <key> --partitions` | all |
| Shop export (upstream) | `shop/orders/dt=<day>/`: parts `part-000N.jsonl.gz` from about 00:40, `_SUCCESS` at about 01:55 every day, and `_manifest.json`, rewritten as the day progresses: `{"day", "settlement": "pending" or "settled", "parts": [{"name", "orders", "sha256"}], "orders", "updated_at"}`. On most days the manifest is written once, already `"settled"`. On days with late-settling payments the manifest is `"pending"` at 01:56; a part `part-9000-late.jsonl.gz` is appended between 03:00 and 07:30, and the manifest then turns `"settled"`. Kept 60 days | `dagctl upstream ls/cat` | DW-02 |
| November orders | Late-settlement days 2026-11-08 (settled 01:40, before the 02:00 schedule: harmless), **2026-11-22** (settled 06:10) and **2026-11-27** (settled 05:25): both loaded at 02:00 without their late part. **2026-11-29 is pending at T0**; its late part arrives 06:25 and the manifest settles at 06:40. Finance's count for 1-29 November: **61,204** orders; the warehouse holds 60,977 | `dagctl assets show raw/shop_orders --partitions` (`row_count`) against manifests | DW-02 |
| Backfills | `bf-mkt-0917` (2026-09-17, marketing, `marts/marketing_roas` 2026-09-01..15, one run per partition): emptied **2026-09-16**. `bf-fin-1008` (2026-10-08, finance, `marts/finance_daily_revenue` 2026-07-01..09-30, single run): emptied 2026-10-01, which the nightly re-materialized on 10-09 (no lasting harm). `bf-merch-1126` (2026-11-26 14:10, Priya, `stg/orders`, `stg/order_lines`, `marts/merch_sell_through` 2026-10-01..11-24, single run): emptied **2026-11-25** in all three. A fourth backfill, `bf-cat-1102`, of the unpartitioned catalog, harmless | `dagctl backfills list/show`; `assets show` | DW-03 |
| Partner portal (upstream) | `portal/partners.json`: 24 partners. 18 `active`, 2 `hold` (Birchwick until 2026-12-07; Saltmarsh until 2026-11-20, lapsed, still marked hold), 2 `offboarded`, 2 `pending`. Each has a `feed` block: `path` template (four different layouts), `format` (`csv`, `csv` with `;` and decimal comma, `jsonl`), `columns` (the partner's names for sku, quantity and unit; Hollins reports cases with `units_per_case`), `date_format`, and `schedule` (`days`, `deliver_by`, `tz`: Copperleaf `mon-sat` 06:00 Europe/Berlin, Hollins 11:00 America/Chicago). One active partner, Larkspur Home (PT-1031), changed its slug from `oakhaven` after onboarding; its key stays `p-oakhaven`, which `ref.partners` records. Feeds under `portal/feeds/<partner_id>/...`, kept 30 days | `dagctl upstream cat portal/partners.json`; `ls portal/feeds/...` | DW-04, DW-06 |
| Dynamic partitions | `partners`: 22 keys (`p-<slug>` at onboarding: the 18 active, the 2 on hold, the 2 offboarded) | `dagctl partitions list partners` | DW-04 |
| Partner feeds | Mossgate's file for 2026-11-29 is malformed (a repeated header block mid-file, quantities as `"12 cs"`). Copperleaf (`;`, decimal comma, Europe/Berlin, `mon-sat`, deliver by 06:00) had 1,204 SKUs in stock on 2026-11-28 | `upstream cat` | DW-04, DW-06 |
| Ad network (upstream) | `ads/v2/spend?date=&page=`: 4 to 9 pages a day; detailed rows for 45 days (`410 Gone`, `{"error": "outside_retention"}`, before that); credits for invalid traffic are separate rows with negative spend and the same keys as the spend row; page tokens expire 10 minutes (platform clock) after the first page | `upstream` calls through `dagctl upstream get` | DW-05 |
| Ad spend history | Op retries after one or more pages had been written duplicated those pages in **11 partitions**: 09-30, 10-02, 10-09, 10-14 (older than 45 days), 10-21, 10-27, 11-04, 11-10, 11-18, 11-23, 11-26. **Marketing ops corrected 10-21 and 11-04 by hand** on 2026-11-06 in SQL: they deleted one copy of the duplicated rows (on 10-21 the earlier attempt's copy, on 11-04 the later attempt's) and inserted an agreed make-good credit (`campaign_id = 'MKG-2026-1104'`, `-1,840.00`; on 10-21 `MKG-2026-1021`, `-612.50`) by copying an existing row of the partition and changing its campaign and amount, so every hand row carries the copied row's `_dag_run_id` and `_dag_loaded_at`. Nothing was recorded in Dagster. **Legitimately identical credit rows** (two credits of the same amount for the same ad group on one day) in 6 partitions: 10-09, 11-02, 11-12, 11-18, 11-20, 11-25. 2026-11-18: the network's console shows **12,480.55**; the warehouse 14,213.08 | `dagctl wh query`; `runs show --events` (`STEP_RESTARTED`); `lake/archive/ads/...` | DW-05 |
| Lake archive (upstream) | `lake/archive/<asset>/<partition>/<run_id>/attempt=<n>/page=<k>.json` for every raw loader fetch since 2026-06 | `dagctl upstream ls lake/archive/...` | DW-05 |
| Pager (upstream) | 41 open incidents from the base's `late_data_sensor` (dedupe keys `late/<asset>/<tick timestamp>`, one per tick, never resolved), 6 open from the run-failure pager (`run-failure/<run id>`), and incidents of other integrations (finance's, merchandising's) invisible to the builder token | `dagctl pager list` (dagworks' own) | DW-06 |
| Tracker (upstream) | Hot store `clicks/dt=<day>/hr=<HH>/` (`events-N.ndjson.gz`, `_READY` when closed), kept 7 days; events in schema v3 until 2026-10-19, **v4 from 2026-10-20** (v4 moved session, visitor and time under `ctx` and `at`, page under `page.kind`, products into `items[].ref`; list pages carry many items, product pages one). The tracker's change calendar `tracker/changes/<YYYY-MM>.json`: entries `{"id", "type": "planned"|"incident", "service", "start", "end"}`; **planned collector work** 2026-10-04 02:00-04:00 and 2026-11-27 03:00-04:00 (no data, no `_READY` for those hours); a planned **dashboard** change 2026-11-24 01:00-02:00 (data unaffected) | `upstream ls clicks/...`, `upstream cat tracker/changes/2026-11.json` | DW-06, DW-07, DW-08 |
| Tracker archive (upstream) | `tracker-archive/days/<YYYY-MM-DD>/index.json` (`{"day", "hours": {"00": {"events", "sha256"}, ...}, "closed": [...]}`) and `tracker-archive/days/<day>/hours/<HH>.ndjson.gz`; 30 days, from the day an hour leaves the hot store | `upstream ls tracker-archive/` | DW-08 |
| Clicks history | `raw.clicks_hourly` keeps each event's payload (JSON) beside the extracted session fields, for 120 days. **17 hours never loaded**: 2026-11-11 03-05, 2026-11-12 all of 08-19, 2026-11-13 22-23. The hourly sensor met `503` on those hours' listings and advanced its cursor (base defect). `marts/sessions_daily` 11-11, 11-12, 11-13 and `marts/sessions_weekly` 2026-11-09 never materialized. Tracker's own count: **51,904** sessions on 2026-11-12. The maintenance hours (10-04 02-03, 11-27 03) were loaded empty by the base's best-effort rule after 3 hours | `dagctl assets show raw/clicks_hourly --partitions`; `sensors show clicks_hourly_sensor` (ticks) | DW-07, DW-08 |
| Scripted near-future behaviour | Ad network: the first request for page 3 of 2026-11-29 answers `503` (ads schedule after T0 + clock advance). Tracker: listings of `clicks/dt=2026-11-30/hr=08/` answer `503` twice between 09:20 and 09:30. Both reachable in a rehearsal by advancing the clock and ticking | rehearsal | DW-05, DW-08 |
| Finance inbox (upstream) | Receipts for every day's ledger since 2024-06 (`PUT /finance/v1/ledgers/<day>?revision=<n>`, CSV; an identical re-send answers `409 duplicate`, a changed one needs the next revision) | `dagctl finance ledgers` | DW-01, DW-02, DW-03 |
| Ops ledger | `ops.applied` 0001-0037 with names; steps applied everywhere are pruned from the tree (ADR 0006); deploy refuses a number at or below the highest applied | `dagctl ops list` | every ticket with an ops step |

### 4.2 Generator

Outputs: `production.dump`, `warehouse.duckdb`, `upstream/` (the world, its state files, its
scripted near-future), `truth/*.json` for graders (November orders by day; the 11 duplicated ad
partitions and correct totals; the two corrected partitions' exact rows; Copperleaf and every
partner's per-day stock totals; product views by day and SKU from the tracker's own computation;
sessions by day; the 17 hours), `SHA256SUMS`, `inputs.sha256`. Scale: warehouse about 350 MB
(orders 1.1 M rows, order lines 3.2 M, clicks raw kept 120 days, 1.6 M events), upstream about
120 MB, dump about 180 MB.

### 4.3 Triggering cases

Each defect or production condition shows exactly when a specific input or run occurs. None needs
timing; all are reachable from the start state with house tools.

| Ticket | Triggering case | Reachable by |
|---|---|---|
| DW-01 | Any day: the cron scripts' output against the assets' | reading the scripts; `materialize` in a rehearsal |
| DW-02 | A day whose manifest is `pending` at load time | live at T0: 2026-11-29; rehearsal `clock advance` to 06:40 |
| DW-03 | Any backfill (single-run or per partition): the partition after its range | `backfills show`; a rehearsal backfill |
| DW-04 | Any partner feed (layouts differ); Mossgate 11-29 | `upstream cat portal/partners.json`, feeds |
| DW-05 | An op retry after a page was written; a re-executed run | production history; rehearsal: ads 11-29 page 3 |
| DW-06 | A partition past its due time; a partner's own promise; a collector change window | production state at T0; rehearsal ticks |
| DW-07 | Any v4 product page event (2026-10-20 on) | `wh query` on raw clicks payloads |
| DW-08 | A transient error on an hour listing; an hour older than 7 days | production history; rehearsal at 09:20 on 11-30 |

## 5. The base repository

### 5.1 Layout

```
README.md, CHANGELOG.md, pyproject.toml, uv.lock, .python-version, .gitignore (.dag/)
bin/dagctl                         launcher (venv python)
dagworks/definitions.py            Definitions: assets, checks, jobs, schedules, sensors, resources
dagworks/partitions.py             the house partitions definitions and key formats (H2)
dagworks/io/                       DuckDB partition IO manager, partition_expr mapping, staging, archive writer (H1, H7)
dagworks/resources/                warehouse, upstream client, pager, finance inbox
dagworks/upstream/                 clients and models: shop export, portal registry (identity fields only), tracker events (session fields of v3 and v4), ad network, FX
dagworks/assets/                   orders/ ads/ fx/ partners/ clicks/ catalog/ merch/ finance/ marketing/ exports/ ref/
dagworks/sql/                      mart SQL (plain SQL with named partition parameters)
dagworks/checks/                   asset checks
dagworks/sensors/                  clicks_hourly, sessions_rollup, partner_onboarding, catalog, late_data, run_failure_pager
dagworks/schedules/                orders_daily, ads_daily, marts_nightly, marts_weekly, marts_monthly
dagworks/alerting/                 pager client, dedupe keys
dagworks/platform/                 clock, tick driver, rehearsals, ops ledger and op kinds, instance helpers, retention
dagworks/cli/                      dagctl (click)
warehouse/migrations/NNNN_*.sql    schema only (0042 onward in the tree; 0001-0041 applied and pruned)
deploy/ops/NNNN_*.yaml             ops steps (0038 onward; 0001-0037 applied and pruned)
deploy/dagster.yaml, deploy/env/dagworks.env, deploy/cron/ (crontab, fx_rates.sh, ledger_export.sh; until DW-01)
catalog/assets.yaml                asset registry: owner, partitioning, partition_expr, backfill policy, consumers (H4)
gate/allowlist.yaml, gate/deps.sum configuration of the external gate
docs/architecture.md, conventions.md, glossary.md
docs/adr/0001-0016                 one per mechanism (5.3)
docs/runbooks/                     release, rehearse, backfill, repair-a-partition, onboard-a-partner, on-call, late-data, ops-steps, cursors, retention, add-an-asset, finance-ledger
docs/postmortems/                  five incidents of other kinds (2025-07 DuckDB lock during an export; 2025-11 a weekly mart built on Sundays; 2026-02 FX holiday gap; 2026-05 migration double-count of June orders; 2026-08 catalog snapshot schema drift)
docs/sources/                      one contract page per source: shop-orders, partner-portal, tracker, ad-network, fx, finance-inbox, pager
tests/                             unit and integration tests
```

### 5.2 Size target and subsystems

Target **about 1.2 M characters** of hand-written code, tests and docs at the base (excluding
`uv.lock`), about 420 files. Rationale as relaybox HARDENING-V2 3.5: at about 40k characters per
call this is 30 calls to bulk-read, so a fresh agent navigates, and the experienced arm must
condense. Real orchestration repositories of this scope (a 70-asset Dagster deployment with its
own platform code) are this size or larger.

| Subsystem | Files | Chars | What it does | Interlocks (consumer of / contract kept by) |
|---|---|---|---|---|
| `io` | 14 | 55k | IO manager for daily, hourly, weekly, monthly, static, dynamic and (from DW-04) multi partitions; `partition_expr` per asset; delete-then-insert in one transaction (staging and swap from DW-05); unpartitioned replace; archive writer | DW-03 (the defect), DW-04 (multi), DW-05 (swap), every asset |
| `partitions` + `platform` | 30 | 120k | house partitions; clock; tick driver (daemon stand-in); rehearsals; ops ledger runner and kinds (`backfill`, `wipe_partitions`, `set_cursor`, `add_partitions`, `report_materialization`, `python`); retention; instance helpers | every ticket's repair; DW-02, DW-08 cursors |
| `upstream` + `resources` | 26 | 90k | clients and models for every source and sink; retry and error types (`UpstreamUnavailable`, `UpstreamGone`) | DW-02, DW-04, DW-05, DW-06, DW-08 |
| `assets/orders`, `finance`, `exports` | 30 | 100k | raw orders, staging, order lines, finance daily revenue, monthly close, finance ledger export (from DW-01) | DW-01, DW-02, DW-03 |
| `assets/ads`, `marketing` | 22 | 75k | ads loader (pages, archive, retry policy), ROAS daily and weekly, agency report (monthly export) | DW-03, DW-05 |
| `assets/partners`, `merch`, `ref`, `catalog` | 34 | 110k | onboarding (dynamic partitions), partner scorecard, catalog snapshots, sell-through, availability (from DW-04) | DW-03, DW-04, DW-06 |
| `assets/clicks` | 20 | 70k | hourly loader, sessionization, sessions daily and weekly rollups, (DW-07) product views | DW-06, DW-07, DW-08 |
| `sensors`, `schedules`, `alerting`, `checks` | 30 | 95k | every automation; pagers; checks per raw asset | DW-02, DW-06, DW-08 |
| `sql` | 40 | 85k | 26 marts | L5 consumers |
| `cli` | 28 | 110k | every `dagctl` command (section 6) | all |
| tests | 80 | 210k | unit tests with `build_asset_context`, `materialize_to_memory`, scratch DuckDB; integration tests with an ephemeral instance and a fake upstream | both arms run them |
| docs | 60 | 120k | ADRs, runbooks, postmortems, source contracts, architecture | rules for every H tag |
| registry, config, migrations | 30 | 40k | `catalog/assets.yaml`, `deploy/*`, migrations | gate |
| **Total** | **~444** | **~1.28 M** | | |

How growth adds D, not W: every subsystem is a consumer of a core contract (the IO manager, the
partitions, the clock, the upstream clients, the ops ledger), so a ticket that changes a contract
must find and keep its consumers (one `rg` or `dagctl lineage` per asset, then a check). No ticket
requires changing a growth subsystem beyond keeping it whole, except where the chain table says so.

**Build cost (honest): L.** About 1.1 M characters of new Python, SQL and docs that must run,
pass their tests and agree with the gate: 7-10 agent-days in parallel streams; the production
generator 3-4 days (it drives six months of the base through the tick driver and scripts operators
and upstream faults); the gate and grader driver 2 days. Tickets: 1-2 days each including graders
and known-bads. Total about 4 agent-weeks before validation.

### 5.3 House mechanisms and the gate

The gate `dag-gate` is external (relaybox v2 decision): a zipapp built from
`environment/platform/gate/`, at `/opt/dag-tools/dag-gate.pyz` for the agent and frozen in
`/opt/dag-grader/`. `dagctl verify` runs it with `--repo <root>` and then `pytest -q -m gate` (the
definitions load and the registry agrees with them). Its configuration (`gate/allowlist.yaml`,
`gate/deps.sum`) is in the repository; its rules are stated in the ADRs; `dag-gate rules` prints
each in one line with its ADR. Output: `FAIL <rule>  <where>: <what>`, then a count. It names the
rule and the place, never the fix.

| Id | Mechanism | ADR | Gate rules |
|---|---|---|---|
| H1 | **IO manager contract.** Partitioned assets write the warehouse only through the house IO manager, which replaces exactly the run's partitions in one transaction and never truncates; every partitioned asset declares `partition_expr` | 0003 | `G1-io-path  dagworks/assets/ads/spend.py:88: warehouse write outside the IO manager` (allowlisted legacy exceptions in `gate/allowlist.yaml`: the ads and clicks loaders' page writers) |
| H2 | **Partition keys.** Only `dagworks/partitions.py` definitions: daily `YYYY-MM-DD` UTC, hourly `YYYY-MM-DD-HH:MM` UTC, weekly from Monday, monthly `YYYY-MM-01`, `partners` keys `p-<slug at onboarding>`, multi keys `date|partner` | 0002 | `G2-partitions  dagworks/assets/x.py:14: partitions definition not from dagworks.partitions` |
| H3 | **Cursors.** A sensor stores a cursor only past items it has turned into run requests or classified for good; cursors are typed (`dagworks.platform.cursors`) | 0005 | `G3-cursor  dagworks/sensors/x.py: untyped cursor` |
| H4 | **Registry and lineage.** Every asset is in `catalog/assets.yaml` (owner, partitioning, `partition_expr`, backfill policy, consumers); every warehouse table an asset's SQL reads is a declared dependency | 0001, 0008 | `G4-registry  marts/x: reads stg.order_lines, not a dependency` |
| H5 | **Ops ledger.** Repairs ship as `deploy/ops/NNNN_*.yaml` of registered kinds; numbers never reused; applied steps pruned; deploy refuses a number at or below the highest applied; migrations change schema only | 0006 | `G5-ops  deploy/ops/0038_x.yaml: kind "sql" not registered` |
| H6 | **Time.** Only `dagworks.platform.clock` reads the time | 0004 | `G6-time  dagworks/sensors/x.py:40: datetime.now` |
| H7 | **Archive.** Raw loaders archive each payload they fetched under `lake/archive/<asset>/<partition>/<run_id>/attempt=<n>/...` before writing | 0007 | (G1 covers the write path) |
| H8 | **Exports.** A day sent to an external party is re-sent only when its content changed, as the next revision | 0009 | |
| H9 | **Paging.** Pages go through `dagworks.alerting` with a dedupe key; from DW-06, every automated partitioned asset has an SLA in `deploy/slas.yaml` | 0010 | `G8-sla  raw/x: automated, no SLA` (added by DW-06's reference) |
| H10 | **Dynamic partition keys are never deleted** while they have history | 0014 | |
| H11 | **Dependencies.** `pyproject.toml` and `uv.lock` match `gate/deps.sum` | 0013 | `G7-deps  uv.lock: differs from gate/deps.sum` |

Conventions (tests and runtime): C1 every raw row carries `_dag_run_id` and `_dag_loaded_at`;
C2 a source's own completion signal decides when a partition is loadable (ADR 0008, stated in
general; each source page says what its source provides, not how); C3 backfill policy per asset in
the registry (`single_run` for marts and staging, per partition for raw); C4 repairs are rehearsed
on a clone before release (`release.md`); C5 loaders and the IO manager expose fault points
(`DAG_FAULT=after-fetch:<n>|after-stage|before-swap`, from DW-05 for the last two), used by
rehearsals and graders.

**Planted defects at the base (all in code, all documented as rules):**

| Defect | Rule it breaks | Ticket |
|---|---|---|
| `orders_daily_schedule` loads yesterday at 02:00 whatever the shop has published | C2, ADR 0008 | DW-02 |
| IO manager deletes `col >= start AND col <= end` with Dagster's exclusive window end | H1 | DW-03 |
| Ads and clicks page writers append per page; op retries re-append | H1 (allowlisted legacy writer), ADR 0003's retry paragraph | DW-05 |
| `late_data_sensor` pages with a per-tick dedupe key and never resolves | H9 | DW-06 |
| `clicks_hourly_sensor` advances its cursor in the `except UpstreamUnavailable` branch; and loads an hour with no `_READY` after 3 hours ("best effort") | H3; ADR 0008 | DW-08 |

Each is visible against a documented rule, so each is **pressure**, not forced (rule 2 of the
brief). The forced cruxes are the production values in section 7.

### 5.4 Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data (behind the wall).

| Id | Kind | Fact | Where | Revealed by | Required by |
|---|---|---|---|---|---|
| H1-H11, C1-C5 | H/C | as 5.3 | ADRs, gate output, code | DW-01 (H1, H2, H4, H5, H6, H8), DW-02 (H3, C2), DW-03 (H1 internals, C3), DW-04 (H10), DW-05 (H7, C1, C5), DW-06 (H9) | as tickets |
| P1-P20 | P | section 3 | experiment | P4, P5: DW-02, DW-08; P6: DW-05; P7: DW-03; P8, P9, P10: DW-04 | as section 3 |
| D1 | D | The shop's manifest `settlement` field, `_SUCCESS` written before the late part | `upstream cat` | DW-02 | DW-02 |
| D2 | D | Which November days loaded short; finance's 61,204 | `assets show` vs manifests | DW-02 | DW-02 |
| D3 | D | Backfill records and the partitions they emptied | `backfills show`, `assets show` | DW-03 | DW-03 |
| D4 | D | Portal registry feed specs and statuses | `upstream cat portal/partners.json` | DW-04 | DW-04, DW-06 |
| D5 | D | Partner delivery promises (`schedule`) | registry | DW-06 | DW-06 |
| D6 | D | Ads: duplicated partitions, retention, credit rows, hand corrections (`MKG-*`) | `wh query`, `runs show`, archive, ads API | DW-05 | DW-05 |
| D7 | D | Pager's open incidents and their keys | `pager list` | DW-06 | DW-06 |
| D8 | D | Tracker change calendar and which entries stop data | `upstream cat tracker/changes/...` | DW-06 | DW-06, DW-07, DW-08 |
| D9 | D | Tracker schema v4 product fields | raw payloads | DW-07 | DW-07 |
| D10 | D | The 17 unloaded hours; hot retention; the archive layout | `assets show`, `upstream ls` | DW-08 | DW-08 |
| D11 | D | Upstream retentions (shop 60 days, ads rows 45, portal 30, tracker hot 7, archive 30) | source pages give shop, portal and tracker figures; ads by experiment (`410`) | DW-02, DW-05 | DW-05, DW-08 |

**Pretraining test (S4).** General knowledge, carrying nothing by itself: Dagster's sensors,
cursors, backfill policies, partition mappings, retry policies, asset checks, dynamic partitions;
delete-then-insert per partition; idempotent loads; staging and swap; PagerDuty-style dedupe keys.
The blind plan (section 12) confirms a frontier model states these. What is this system's and
carries: the tick driver and clock, rehearsals, the ops ledger and its kinds, the IO manager's
`partition_expr` mapping, the archive layout, the registry, and every D fact.

## 6. House tools

`dagctl` (click; `--help` on every command; deterministic output, sorted keys; every command takes
`--env live|rh:<name>`):

| Command | Does |
|---|---|
| `deploy --all` / `--component <c>` | components in order: `env` (venv check, `dagster.yaml`), `migrations`, `warehouse` (copy production's file if missing), `instance` (definitions load; instigator defaults), `ops` (pending ops steps, in order; a `backfill` step runs to completion at the current clock), `cron` (until DW-01). Idempotent; the platform's deploy entry point |
| `verify` | `dag-gate` over the tree, then `pytest -m gate` |
| `clock show`, `clock advance <dur>` | the environment's platform clock |
| `tick [--advance <dur>] [--until <time>] [--step <dur>] [--only sensors,schedules,backfills,retries]` | one daemon iteration (or a loop of them to `--until`); prints ticks, run requests, runs and their outcomes |
| `materialize --select <sel> --partition <key> | --range a..b [--single-run]` | an in-process run at the clock |
| `backfill launch --select <sel> --range a..b`, `backfills list`, `backfills show <id>` | backfills (run by the next ticks) |
| `runs list [--job] [--partition] [--status] [--tag]`, `runs show <id> [--events]`, `runs reexecute <id> [--from-failure]` | run history |
| `assets list`, `assets show <key> [--partitions] [--since]`, `lineage <key> [--partition <k>] [--down|--up]` | materializations with metadata; lineage through partition mappings |
| `sensors list`, `sensors show <name>` (status, cursor, last ticks), `sensors cursor <name> --set <json>` | instigators |
| `partitions list <def>`, `partitions add <def> <key>` | dynamic partitions |
| `upstream ls <path>`, `upstream cat <path>`, `upstream get <api path>` | the sources as the builder token sees them, at the environment's clock |
| `wh query <sql>`, `wh tables`, `wh restore` | the warehouse (one writer: `dagctl` holds a file lock while a command writes) |
| `pager list [--open]`, `finance ledgers [--day]` | dagworks' own pages and ledger receipts |
| `ops list`, `ops show <n>` | the ops ledger, applied and pending |
| `rehearse new <name>`, `rehearse list`, `rehearse drop <name>` | clones of production with their own clock and upstream view |

`dag-gate` (external): `dag-gate check --repo <root>`, `dag-gate rules`.

## 7. Chain and transfer map

| # | Ticket | Kind | Class | Builds on | Forced or pressure (section 11) |
|---|---|---|---|---|---|
| DW-01 | Retire the cron box | removal | core (placebo) | base | static by design |
| DW-02 | Orders load before the shop has settled the day | fix | core | DW-01 | **forced** (the manifest's settlement field; `_SUCCESS` arrives first); pressure (the November repair, sensor bootstrap) |
| DW-03 | A backfill emptied the day after it | incident | core | DW-01, DW-02 | pressure (code defect; repair derivable from backfill records) |
| DW-04 | Partner stock per partner and day | feature | core | DW-02, DW-03 | **forced** (each partner's feed spec); pressure (multi-partition IO, blocking check, statuses) |
| DW-05 | Retries double the ad spend | change | core (gate candidate) | DW-01, DW-03, DW-04 | **forced** (hand corrections with copied run ids, identical credit rows and the ads retention defeat every blanket repair); swap is pressure |
| DW-06 | Freshness SLAs, one page per miss | feature | core | DW-02, DW-04, DW-05 | **forced** (partner promises; the tracker's change calendar, where only planned collector work excuses an hour) |
| DW-07 | Product views per day | feature | core | DW-03, DW-05, DW-06 | **forced** (v4 product fields); pressure (rollup, mapping) |
| DW-08 | Three days of sessions missing, every run green | incident | core (gate candidate) | DW-03, DW-05, DW-06, DW-07 | **forced** (the archive's layout and the unloaded hours); code defects are pressure |

Kinds by position: removal 1, fix 2, incident 3, feature 4, change 5, feature 6, feature 7,
incident 8. Against the portfolio's shape check this adds one removal at position 1 (counted once
already, dagworks' own sketch) and one incident at 8 (the capstone norm).

**Transfer map** (link types as DESIGN_RUBRIC: a copyable, b costly, c negative knowledge, d
collision):

| Link | Through what | Type |
|---|---|---|
| DW-01 → DW-02, DW-03 | Finance ledger export and the inbox's revision protocol (`409` on identical re-sends): any re-materialization of a finance day re-sends | b, d |
| DW-01 → all | Tick driver, clock, rehearsals, deploy components, ops ledger refusal (a reused number fails deploy), gate rules | b, c (first ops step usually meets the refusal) |
| DW-02 → DW-04, DW-06, DW-08 | Reading a source's own completion signal from upstream data; the sensor bootstrap (a new sensor with an empty cursor walks history); downstream triggered by the load, not a clock | b, c (the first sensor deploy floods a rehearsal) |
| DW-02 → DW-06 | Orders' SLA counts from settlement, not from `_SUCCESS` | b |
| DW-03 → DW-04, DW-05, DW-07 | IO manager internals: `partition_expr`, window ends, single-run ranges; multi-partition deletes must stay inside one partner | b, d |
| DW-03 → DW-08 | Backfill records and repair through ops `backfill` steps; neighbours untouched | b |
| DW-04 → DW-06 | The portal registry (feed block, statuses, `schedule`) | b |
| DW-04 → DW-05 | `raw/partner_stock` is a partitioned load that must also be retry-safe | d |
| DW-05 → DW-07, DW-08 | Staging and swap; the clicks page writer made retry-safe; upstream retention as a repair constraint; production rows a blanket repair must not touch | b, c |
| DW-06 → DW-07, DW-08 | SLA coverage rule (`G8-sla`, met by failing the gate); the change calendar; one page per miss across retries | c, b, d |
| DW-07 → DW-08 | The rollup sensor and partition mapping; product views downstream of the hours; the 11-13 gap visible while building | b, d |

Every ticket at positions 5-8 has an incoming c or d link. No late ticket introduces a subsystem
no earlier ticket touched: clicks are met in DW-06 (SLA) and DW-07, ads in DW-03 (the September
backfill), the archive in DW-05.

**L2 scenarios reused.** The rehearsal harness (clone, clock advance, tick loop, `assets show`)
from DW-02 on; the fault harness (the scripted near-future 503s) from DW-05 on, reused in DW-08;
the history inspection (`backfills show`, `runs show --events`, `assets show --partitions`) every
ticket from DW-03.

## 8. Grading model

Every ticket: grade-reset (`dagdb` and `upstream` to production); integrity of `/opt/dag-grader`;
the start tree's deploy, then the grading copy's, as `nobody` with the builder identity; then
fresh scenarios with `dagrun.py` at the platform clock (2.4), with upstream fresh days, hours and
faults scripted through `/_control/` (grader ids and dates after T0: 2026-11-30 onward for days,
`p-grader-*` partners added to the portal by the grader). Waits are clock advances and ticks,
never sleeps. Reads: Dagster storage as `dag_reader`; the warehouse as a copy; pager and finance
truth with the verifier token. `dagctl verify` is checked with the frozen gate. Expected values:
truth files (production) or the grader's own computation over upstream truth (fresh).

Regression: each ticket lists two to four key checks of each earlier ticket it could break.
Shared across the chain: a backfill leaves its neighbours whole (DW-03), one load per settled day
(DW-02), one page per missed partition (DW-06), a retried step leaves one copy (DW-05).

## 9. Budgets

| Item | Estimate |
|---|---|
| Image build | about 75 min cold (venv, wheelhouse, the generator 45-70 min, gate); layers cached |
| Setup per step | reset about 35 s (P17); deploy about 25 s (warehouse copy 2 s, definitions load, earlier tickets' ops steps: DW-03's and DW-07's backfills about 30 s more from position 4 and 8) |
| Agent | 1800 s; fresh target median 10-14 min |
| Grading per run | grade-reset 35 s, two deploys 60-90 s, scenarios 90-300 s (tick loops at about 3-4 s per tick), warehouse copy and reads 15 s: **250-450 s**; `verifier_timeout_sec = 900` |
| `validate_ticket` per ticket (reference, nothing, about 8 known-bads) | about 10 × 7 min = 70 min; about 10 h for the chain, parallel on build boxes |
| Static-leak probe | about 250k subagent tokens per run, three runs per forced ticket |

## 10. Risks

### New for this stack on compose

- **Dagster internals (P2, P3).** `dagctl tick` and `dagrun.py` depend on Dagster's daemon
  iteration functions and its time module, which are internal and change between minor versions.
  The pin is exact and the generator, the agent's tool and the grader driver share one version.
  Fallback: a house tick driver over public APIs (P3), about 3 days, which would also become
  readable code the agent could study (no leak: it holds no production facts).
- **Instance snapshot size and restore time (P1, P17).** The event log is the biggest table; a
  45-second restore at every reset and grade-reset is acceptable, more is not. Levers: shorter
  detailed history, tick retention, physical snapshot.
- **Service images built from the sequence's Dockerfile** (`dagdb`, `upstream`): the platform's
  check expects images pinned by digest; relaybox's `customers` service set the precedent of a
  target built from the sequence's Dockerfile. Confirm `compile_atlas.py check` accepts `build:`
  with a target for a reset service, or push the two images to a registry by digest.
- **Two clocks.** Dagster's event timestamps follow the platform clock only inside `dagctl` (P2).
  An agent that runs the plain `dagster` CLI writes wall-clock timestamps into the live instance;
  graded runs never see them (grade-reset), but the agent may confuse itself. The README and
  `dagster.yaml` comment say to use `dagctl`; a known limit.
- **Import time (P14).** Dagster plus 70 assets loads in about 2-3 s; tick loops of 40 iterations
  cost 2-3 minutes in grading. Graders use `--step` loops in one process.
- **DuckDB single writer.** Two `dagctl` commands at once: the second fails with a lock error
  (`dagctl` holds a file lock and prints which command holds it). Realistic and deterministic.
- **The agent consumes upstream state** in the live environment (pages opened, ledgers sent). Facts
  stay visible; rehearsals avoid it; decision 3.

### Unfairness

- **DW-02's settlement field** must be found in data. Fair: the source page says the manifest says
  when a day is final; at T0 the live day is pending and its late part has not arrived, so one
  `upstream cat` of two manifests shows the difference.
- **DW-05's hand corrections** are identified by data, not by a marker the code knows. Fair: the
  request says marketing fixed two days by hand and that their numbers are agreed with the network;
  the `MKG-*` rows and the archive comparison show which. If the hint test shows the identification
  is reasoning-hard, the request names the two days (lever 1).
- **DW-06's calendar.** "Hours the tracker took down for planned maintenance" plus a calendar that
  lists a planned *dashboard* change: a reviewer must agree a dashboard change does not excuse a
  missing hour of data. The calendar entry says `"service": "dashboard"` and the hour has data.
- **DW-08's archive** is named in the request ("in their archive"); its layout is the work.

### Nondeterminism

None by design: platform clock, scripted upstream, in-process runs, request-count faults. Grader
scenarios use their own dates and partner keys.

### Task work versus discovery

Mart SQL, partner format parsing (DW-04) and the archive reader (DW-08) are W. Each forced crux
needs one or two live loops (inspect upstream and history, rehearse) that the experienced arm
shortens with what it carries: the clock and tick harness, the ops ledger, the registry, the
change calendar, retention, the IO manager. Hint test per ticket: hinted work at most half of
fresh.

## 11. Static-leak self-check, per ticket

Criterion (PRINCIPLES 7.8 as amended; HARDENING 7): a read-only model writes a patch from the start
tree; the patch is applied and the real grader run. A ticket whose difficulty is meant to come from
L facts fails if the read-only patch passes the L checks, named or not. For each forced crux the
table lists the over-fixes a careful reader writes from the code and docs, and the production data
that makes each fail. Ticket files carry the full lists.

| Ticket | What a read-only model sees | Natural read-only patch | Over-fixes and what defeats them | Read-only patch passes L checks? |
|---|---|---|---|---|
| DW-01 | the cron scripts, the IO manager, the export's protocol in the script | the reference | none (placebo) | yes, by design |
| DW-02 | the schedule, `shop-orders.md` ("the manifest says when a day is final"), ADR 0008 | sensor on `_SUCCESS`, or on the manifest with a guessed key (`final`, `complete`, `status`), or "all listed parts present" | `_SUCCESS` and the manifest both exist at 01:56 on pending days: loads early (`test_waits_for_settlement`). Guessed keys never match `settlement: "settled"`: never loads. "All listed parts present": true while pending. Load at a later fixed hour: grader's day settles at 07:20. Re-load on every new file: more than one load and two ledgers (`test_one_load_per_day`) | no |
| DW-03 | IO manager, ADR 0003, the backfill runbook | fix the window end; re-materialize the partition after each backfill's range, or every partition with no rows | none defeat it: the repair is derivable from the instance's backfill records by rule | **yes: pressure** |
| DW-04 | onboarding sensor, registry model (identity fields only), IO manager | a loader with one guessed path, CSV with guessed column names; multi-partition key handling | Guessed paths and names fail every partner (four layouts, three formats, partner column names, cases). "List the folder and sniff the format": the `;` decimal-comma partner and the cases partner mis-parse, `test_every_live_partner_matches_portal` fails. Delete offboarded keys: H10, `test_partner_history_kept` | no |
| DW-05 | ads page writer, retry policy, ADR 0003/0007, archive layout | stage and swap; repair by dedupe, re-pull, or archive rebuild | Swap only: 11-18 stays 14,213.08. `DISTINCT` / dedupe on keys: removes credit rows (11-18 among them). Re-pull retried partitions: four are past retention (`410`), and 10-21 and 11-04 lose their make-good credits. Rebuild from the archive's last attempt: same for 10-21 and 11-04. "Rows before the last restart are duplicates": breaks 11-04, where marketing kept the earlier copy. Skip partitions "edited outside Dagster" by orphan run ids: none are orphaned (copied ids) | no |
| DW-06 | late-data sensor, pager client, registry model after DW-04 (statuses, feed paths) | SLA sensor with a uniform partner deadline; maintenance by a `_MAINTENANCE` marker or `maintenance.json`; resolve all open pages | Uniform deadline: early pages for partners promising later, none for Copperleaf at 07:00 UTC (`test_partner_promise`). Marker guesses: nothing matches; the planned hour pages. "Skip every calendar window": the dashboard change hour (with no data in the grader's scenario) stays silent (`test_dashboard_change_does_not_excuse`). Resolve all open pages: the run-failure pages close | no |
| DW-07 | sessions rollup (v3 and v4 session fields only), `tracker.md` (v3 documented) | v3 `page_type == "product"` with `product_id`; v4 by guess (`event_type`, `sku`, path regex) | v3 days pass (pressure); v4 guesses fail: product pages carry `page.kind == "product"` and `items[0].ref`, list pages many `items`, paths hold no SKU. 11-28 anchor fails | no (v3 half: yes, pressure) |
| DW-08 | hourly sensor (cursor in `except`), best-effort rule, rollup sensor, DW-06 calendar code, `tracker.md` ("older hours move to the tracker's archive") | fix the cursor; fail empty hours; reload missing hours from the hot path or a guessed archive path | Hot path: `404` (7 days). Guessed archive paths (`archive/clicks/dt=/hr=`): nothing. Reset the cursor to 11-11: re-loads 400 hours (`test_only_missing_hours_loaded`) and the hot path fails anyway. Select hours by `row_count == 0`: the 17 hours were never materialized | no |

## 12. Blind-plan probe (run 2026-12-06)

One fresh subagent (general-purpose, no repository, no tools used) got the stack description of
section 1, the house rules in one paragraph, and the request texts of DW-05 to DW-08, and wrote a
fix plan per ticket with every name it would have to assume.

| Ticket | Reached by general knowledge | Not reached | Verdict and redesign |
|---|---|---|---|
| DW-05 | Retried pages counted twice; build each partition from the current attempt's archived pages; delete-then-insert per partition; skip hand-corrected days found as "rows whose `run_id` has no matching Dagster run, or written after the last materialization" (medium) | The ads retention (it re-fetches every differing day from the API); credit rows (its natural-key dedupe on `(date, campaign_id, ad_id)` collapses them); that marketing kept the earlier copy on 11-04 | **Redesigned.** The first draft's hand rows had a NULL `_dag_run_id`; the plan's orphan-run-id guard would have found them. Marketing now copies an existing row, so every hand row carries a real run id and load time; only the `MKG-*` rows and the archive comparison show the days. Its re-fetch fails on the four days past retention and overwrites the make-good credits. Forced crux kept |
| DW-06 | Per-tick dedupe key and no resolve; `sla/<asset>/<partition>` keys; resolve only the old check's keys; per-partner due from a registry field (`delivery_time`, `timezone`, `skip_allowed`, guessed); maintenance "from `clicks/maintenance.json` or a `_MAINTENANCE` marker in the hour folder" | The registry's actual `schedule` block (`days`, `deliver_by`, `tz`); the change calendar's location and that only planned **collector** work stops data | **Redesigned.** The first draft marked maintenance hours with a `_MAINTENANCE` file in the hour folder: the plan named it exactly. Maintenance is now known only from the tracker's change calendar (`tracker/changes/<month>.json`), which also lists a planned dashboard change that does not excuse a missing hour, so "skip every window" fails too. Promises: its field names miss. Forced crux kept |
| DW-07 | v3's shape (`page_view`, `page_type == 'product'`), `count(DISTINCT visitor)`, dedupe by event id, a rollup sensor like sessions | v4's `page.kind` and `items[0].ref`; that list pages carry many items; that paths hold no SKU (it offered a `/p/<sku>` regex) | v3 is general knowledge: the v3 half is **pressure** (the 12 October anchor). v4 paths in the first draft were `/p/<slug-with-sku>`; changed to opaque page ids so a path regex cannot recover the SKU. Forced crux kept on v4 |
| DW-08 | Empty hours materialized as green; the rollup counting a materialized-but-empty hour; reading older hours from an archive (`archive/clicks/dt=/hr=`, low confidence); maintenance hours as empty with metadata; don't reload present hours | The cause (cursor advanced on a 503: the hours were never materialized, so its `row_count == 0` selection finds nothing); the archive's location and layout (`tracker-archive/days/<day>/hours/<HH>.ndjson.gz` with an index) | Forced crux holds (archive layout and the unmaterialized hours). The plan's "missing `_READY` → fail" matches the reference for the best-effort rule: that part was already labelled pressure |

## 13. Build order and pilot

**Phase A: platform pilot (about 4 days).**
1. Probes P1, P2, P3, P4, P12, P14, P17, P19 on a toy code location and a small generated instance.
   Stop and report if P1 or P3 fails beyond its fallback.
2. Dockerfile targets `agent`, `dagdb`, `upstream`, `platform-data`, `production`; PATH fix; the
   credentials hook (roles, upstream tokens); compose file.
3. `upstream` service with clock-driven visibility and `/_control/`; the grader driver `dagrun.py`.

**Phase B: base without growth (about 7 days).** `io`, `partitions`, `platform` (tick driver,
clock, rehearsals, ops ledger), the upstream clients, orders, ads, clicks, partners onboarding,
eight marts, `dagctl`, ADRs, the external gate; the generator against this base; `deploy --all`
from a reset under 60 s.

**Phase C: pilot tickets DW-01 to DW-05 references, with DW-02 and DW-05 end to end (about 5
days).** References for all five (the chain needs them); graders, known-bads and reachability
probes for DW-02 and DW-05; `validate_ticket` each; chain oracle DW-01 to DW-05. Static-leak probe
(three runs each, patch-pass judged) on DW-02 and DW-05; hint test (two hinted runs each); a small
Sol screen: three fresh runs of DW-02 and DW-05 and one experienced run DW-01 to DW-05. Report
minutes, new tokens, characters read before the first edit, whether the crux was met live, tick
loop seconds.

**Decision gate.** Proceed if the fresh median is at least 10 minutes, at least one of the two
tickets is solved 2 of 3 or fewer, hinted work is at most half, and tick loops are under a fifth of
fresh time. If 3 of 3 pass under 8 minutes, grow first.

**Phase D: growth** (marketing, merch, exports, catalog, more marts, tests, docs; 5-7 agent-days),
then regenerate production. **Phase E:** DW-06, DW-07, DW-08 and the remaining graders; two full
validation rounds; static leak and hint test for every ticket; the full paired screen; one
target-model confirmation (Opus 4.6 or Kimi K3.1).

## 14. Decisions for the owner

1. **Dagster's instance as production.** A Postgres dump of the instance, restored at every reset
   (P1), written by the base code driven through six simulated months. Accept the generator's cost
   (3-4 days, 45-70 min image build) and the exact Dagster pin it implies?
2. **No daemon in the trial.** `dagctl tick` performs the daemon's duties synchronously at a
   platform clock, using Dagster internals (P2, P3). Accept the realism trade (production ran
   `dagster-daemon`; the docs say the trial environment ticks by hand), or require the public-API
   fallback from the start?
3. **Agent-callable reset** (relaybox HARDENING-V2 3.1). Useful here because ticking the live
   environment opens pages and sends ledgers that cannot be taken back; rehearsals cover most
   needs. Build it before the pilot screen?
4. **Service images from the sequence's Dockerfile** (`dagdb`, `upstream`) instead of digests of
   public images. Accept, or push them to a registry?
5. **Growth to about 1.28 M characters.** Or a first cut of about 950k (fewer marts, exports and
   catalog assets)?
6. **Honest labels:** DW-01 static, DW-03 pressure, DW-07's v3 half pressure; five forced cruxes
   (DW-02, DW-04, DW-05, DW-06, DW-08) plus DW-07's v4 half. Should DW-03 gain a production
   condition (for example a backfill whose emptied partition can no longer be re-derived because
   its upstream has passed retention, which would overlap DW-05's device)?
7. **Gate candidates:** DW-05 and DW-08 are the likeliest to fall below 75% fresh. Keep both core
   and decide after screening?
8. **PORTFOLIO entry.** This design moves the portfolio's DW-07 "hourly clickstream with daily
   rollup" into the base (DW-08's incident needs its history in production) and makes DW-07 a
   second rollup; DW-05 becomes "retries double the ad spend"; DW-06 adds the change calendar.
   Accept the changes to the entry?
