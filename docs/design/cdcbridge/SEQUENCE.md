# cdcbridge

<!-- sequence: cdcbridge | ticket prefix: CB | tool: cdcctl -->

Status: design for the owner's review, 2026-12-06. Nothing is built. Written under hardening
version 2 (HARDENING.md section 7, including the 2026-12-06 rule that every forced crux must
defeat the generic over-fix) and PRINCIPLES 6-7 as amended on 2026-12-05. This is the first JVM
sequence; sections 2.6 and 2.7 cover what is new for that stack on compose.

| | |
|---|---|
| Sequence id | `cdcbridge` |
| Ticket prefix | `CB` |
| Tool | `cdcctl` (a Kotlin CLI in the repository, launched by `bin/cdcctl`), beside the external gate `cdc-gate` |
| Domain | data engineering |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)); `reset = ["db"]`; one never-reset helper, `platform-data` |
| Services | `db`: Postgres 16.6 (`postgres:16.6-bookworm`, pinned by digest), started from a physical production snapshot on tmpfs; the snapshot and the production warehouse are generated together in one image build stage on that same image (2.5), never committed; `platform-data`: fills read-only volumes at start |
| App processes | JVM processes in `main`: `cdcbridge` (the streaming bridge, one process), `cdcctl` (short-lived CLI), the legacy `nightly-dump` job (until CB-07) |
| Language | Kotlin 2.1.20 on Eclipse Temurin JDK 21.0.5, Gradle 8.12.1 (Kotlin DSL, version catalog, dependency locking), offline |
| Key libraries | PgJDBC 42.7.4 (replication API), DuckDB JDBC 1.1.3, kaml 0.67 + kotlinx-serialization 1.7.3, Clikt 5.0.2, HikariCP 6.2.1, SLF4J 2 + Logback, JUnit 5.11, Kotest assertions 5.9; grader side: Python 3.12, pytest, psycopg 3.2, duckdb 1.1.3 |
| Time budget | 1800 s per ticket; verifier 600 s (target about 300 s; PROBES-P 2.1, ruling 8) |

## 1. The system

The data team of **Fernbrook Supply**, an invented B2B office-supplies wholesaler, runs
`cdcbridge`: change data capture from the storefront's Postgres database (`shop`) into the
company's DuckDB warehouse. The storefront team owns `shop` and its schema; the data team owns
the bridge, the warehouse and its reports, and may change the source only through a small set of
functions the storefront's DBAs granted it.

- **Capture.** One long-running JVM process streams logical replication from slot
  `cdcbridge_main` with the `pgoutput` plugin (protocol version 1, publication `cdc_main`) over
  PgJDBC's replication API. It decodes Relation, Begin, Insert, Update, Delete, Truncate and
  Commit messages, keeps a relation cache keyed by relation id, and turns column values (text
  format) into typed Kotlin values through a codec table.
- **Apply.** Transactions are applied to the warehouse in batches. For every replicated table
  `raw.<table>` holds the current state keyed by the table's merge key, with bookkeeping columns
  (`_cdc_lsn`, `_cdc_op`, `_cdc_commit_ts`, `_cdc_synced_at`), and `hist.<table>_changes` holds
  one row per change received. An older change never overwrites a newer one (LSN ordering).
- **Confirm.** The slot's flush position is advanced only to the commit LSN of the last
  transaction whose warehouse transaction has committed (`meta.checkpoints`).
- **Policy.** `tables.yaml` says, per table: the merge key, what a delete does, and what happens
  to each column (kept in the clear, hashed with the house keyed hash, redacted to NULL, or
  excluded). Columns the policy does not list are masked: default-deny.
- **Around it.** Bootstrap and resync of tables from a consistent snapshot; `verify-parity`
  (source versus warehouse, policy-aware); SQL marts that finance, support, legal and the
  catalogue team read; exports built from the marts; data-quality checks; a legacy nightly
  dump of the catalogue tables from before they were streamed; and observability (`cdcctl
  status`, `lag`, a metrics endpoint).

The chain fixes a decimal bug, adds orders, models deletes, adds customers with masking,
recovers from a failover drill that lost changes, follows the shop's schema changes, retires
the nightly dump, and ends with contract terms that went blank. The late tickets turn on what
the earlier ones made the agent learn about this system and this production: how the source
may be changed and what replica identity each table needs, where the warehouse's history is and
what it can and cannot rebuild, how repairs ship as ops steps through the applier, which slots
exist and what they still hold, and how masking and delete policy constrain every rebuild.

### 1.1 Stack and pins

| Item | Pin | Notes |
|---|---|---|
| JDK | Eclipse Temurin 21.0.5+11, from the image `eclipse-temurin:21.0.5_11-jdk-jammy@sha256:<digest>` copied into the agent stage at `/opt/java/openjdk` | One JDK for the agent, Gradle, the bridge and `cdcctl`. A byte copy at `/opt/cdc-grader/jdk` for graders (manifest-checked). No Gradle toolchain auto-provisioning: `org.gradle.java.installations.auto-download=false`, `auto-detect=false`, `org.gradle.java.home` pinned |
| Kotlin | 2.1.20 (Gradle plugin, compiler embedded), `jvmTarget = 21`, `kotlin.compiler.execution.strategy=in-process` | No Kotlin daemon (memory); no kapt, no KSP; one compiler plugin, kotlinx-serialization, from the catalog |
| Gradle | 8.12.1, wrapper with `distributionUrl=file:///opt/gradle/dists/gradle-8.12.1-bin.zip` (also pre-unpacked in `GRADLE_USER_HOME/wrapper/dists`) | `GRADLE_USER_HOME=/opt/gradle-home` (warm: every dependency of the lock, the wrapper, and a build cache seeded from the base tree); offline through `/opt/gradle-home/init.d/offline.init.gradle.kts` (`gradle.startParameter.isOffline = true`) |
| Dependencies | `gradle/libs.versions.toml`, `gradle.lockfile` per module (strict locking), `gradle/verification-metadata.xml` (sha256) | A new dependency fails offline resolution and the gate (`G6-build-inputs`) |
| Postgres | 16.6, `postgres:16.6-bookworm@sha256:<digest>`, named once as the Dockerfile `ARG PG_IMAGE` and used by both the `production` stage and the `db` stage (2.5). Bookworm, not alpine: the production stage runs the base bridge, whose DuckDB JDBC native library is built for glibc, against a server in the same container. The credentials hook needs `sh` (present) | initdb `--locale=C --encoding=UTF8 --wal-segsize=1` (C collation is byte order: no index depends on a libc collation version, so a glibc update in a rebuilt base image cannot corrupt one; the version guard in 2.1 refuses a different minor release or architecture anyway); `wal_level=logical`, `max_replication_slots=16`, `max_wal_senders=16`, `fsync=off` and `full_page_writes=off` (tmpfs; never production-relevant) |
| DuckDB | 1.1.3 on both sides: `org.duckdb:duckdb_jdbc:1.1.3` (bundles linux amd64 and arm64 natives) and the grader venv's `duckdb==1.1.3` | One storage version for the warehouse file; graders read it with their own DuckDB |
| Python (grader only) | 3.12 venv at `/opt/atlas-grader` (pytest, psycopg[binary] 3.2, duckdb 1.1.3) | Graders never import the agent's code |

Login-shell `PATH`: Debian's `/etc/profile` resets `PATH`, so the image links `java`, `javac`,
`jar` and `gradle` into `/usr/local/bin` and writes `/etc/profile.d/10-jvm.sh` (`JAVA_HOME`,
`GRADLE_USER_HOME`, `PATH`). This is the relaybox `go` lesson: a missing `java` on the first
`cdcctl` call cost every fresh run a minute and gave the experienced arm a spurious advantage.
`bin/cdcctl` also resolves `java` from `JAVA_HOME` before `PATH`.

## 2. The platform

### 2.1 Services and what runs where

| Piece | What |
|---|---|
| `db` | Postgres 16.6, image built from the `db` stage of the sequence Dockerfile (`FROM ${PG_IMAGE}`, plus `zstd` and the start script), which copies `pgdata.tar.zst` and `production.meta` out of the `production` stage into `/opt/cdc-production/`: no bind of a host directory, nothing from git. Its start command (as root) checks that `postgres --version`, `uname -m` and the glibc version equal `production.meta` and refuses to start otherwise (the healthcheck then fails loudly instead of a data directory starting on binaries that did not write it), unpacks the tarball into the tmpfs `PGDATA`, sets mode 0700 and owner `postgres`, and execs the image entrypoint, which skips initdb because `PGDATA` is not empty. Every restart is therefore a restore of production, slots and WAL included (P1). Healthcheck: `pg_isready` plus `SELECT 1 FROM pg_replication_slots WHERE slot_name='cdcbridge_main'` |
| `platform-data` | `network_mode: none`. At start it copies, from its own image, `/srv/cdc-production/` (the production warehouse file, read-only for `main`) and `/opt/cdc-grader/` (the graders' toolchain) into named volumes, then reports healthy. `main` waits for it and mounts both read-only. Never reset: nothing in a trial writes them (duckhouse's P22/P23 pattern). Its image copies `warehouse.duckdb` from the **same** `production` stage as `db`'s tarball, because the warehouse's `_cdc_lsn` values and `meta.checkpoints` are LSNs of that one generation run (2.5, pairing guard) |
| `main` | The agent's shell; JDK, Gradle and the warm caches; the repository at `/app`; the bridge and `cdcctl` run here. The live warehouse is a file in the working tree, `/app/.cdc/warehouse.duckdb` (git-ignored, so every step's tree rebuild removes it), attached from `/srv/cdc-production/warehouse.duckdb` by `cdcctl deploy --component warehouse` when missing |
| `odyssey-controller` | Unchanged |

Why a physical snapshot and not a dump. Logical replication state (slots, their
`confirmed_flush_lsn` and `restart_lsn`, the WAL they retain, the transactions still pending in
them) is not in `pg_dump`, and LSN values are not reproducible across fresh clusters. The
warehouse's bookkeeping (`_cdc_lsn` on every row, `meta.checkpoints`, `meta.applied_batches`) and
two tickets (CB-05, CB-08) depend on LSNs agreeing between source and warehouse. A data directory
taken from a clean shutdown keeps all of it byte for byte, so every reset restores the same LSNs,
the same pending backlog and the same slot positions. Size: about 85 MB compressed and 450 MB on
tmpfs with 1 MB WAL segments (P1 measured it); unpack about 0.4 s, restart to healthy about 1.8 s. The data directory and the warehouse are
generated together in the image build, on the image that runs them (PORTFOLIO-REVIEW-1 ruling 2):
a data directory is tied to the architecture, the glibc and the exact Postgres minor release that
wrote it, and LSNs are not reproducible from one generation run to the next (2.5), so the pair is
never committed and never mixed across builds.

### 2.2 Identities and what the agent may change

The credentials hook (`environment/platform/credentials`) sets new passwords with `docker exec
... psql` as the image superuser over the local socket and writes the identity files.

| Role | Attributes and grants | Who |
|---|---|---|
| `cdc_builder` | LOGIN, REPLICATION, CREATEDB; `SELECT` on `app.*`; `EXECUTE` on `cdc_admin.*`; owns schema `cdc_state` in `shop` (the source ops ledger) | the agent (builder identity); code under test during grading |
| `shop_sandbox` | LOGIN; full DML on `app.*` and `EXECUTE` on `cdc_admin.sandbox_ddl` **only in rehearsal clones**: in `shop` it has no `CONNECT` and no grants (revoked after the template copy at snapshot build) | the agent, for scenarios in rehearsal clones (password in the builder identity) |
| `shop_app` | LOGIN; DML on `app.*` | graders (the storefront's writer); never issued to the builder |
| `shop_migrator` | LOGIN; member of `shop_owner` (owner of `app.*`, NOLOGIN) | graders, for the shop's schema changes (CB-06) |
| `cdc_reader` | LOGIN, `pg_read_all_data`, no other privilege | graders, for reads of `cdc_state` and catalog-checked tables |
| superuser | | the hook only; the verifier identity reads the catalog and platform-owned objects only (PLATFORMS: the verifier never runs builder code) |

The identity file also carries the production mask keys (`CDC_MASK_KEY_V1`, `CDC_MASK_KEY_V2`),
which the bridge needs to hash personal data; graders get the same keys in the verifier identity.

**`cdc_admin`** (schema owned by `shop_owner`, functions `SECURITY DEFINER`, `SET search_path =
pg_catalog, pg_temp`, every object qualified) is the DBA-approved interface. It lives in the
snapshot, not in the repository; `\df cdc_admin.*` and `cdcctl source admin-functions` list it,
and `docs/source/dba-interface.md` describes it as the DBAs documented it:

| Function | Does | Refuses |
|---|---|---|
| `add_table(regclass)`, `drop_table(regclass)` | `ALTER PUBLICATION cdc_main ADD/DROP TABLE` | tables outside `app`; a table already a member (`42710`, PG's own error) |
| `set_publish(text)` | `ALTER PUBLICATION cdc_main SET (publish = ...)` | values other than combinations of insert, update, delete, truncate |
| `set_partition_root(bool)` | `publish_via_partition_root` | |
| `set_replica_identity(regclass, text)` | `ALTER TABLE ... REPLICA IDENTITY DEFAULT` or `USING INDEX <name>` | `FULL` and `NOTHING` ("needs DBA approval"); an index that is not unique, partial, deferrable, or over a nullable column (PG's own rules) |
| `sandbox_ddl(text)` | runs one DDL statement on `app` | any database named `shop` (exists so rehearsal clones can rehearse the shop's schema changes) |

Protected writes: the builder cannot write `app.*` in `shop` at all, cannot change replica
identity to `FULL` or `NOTHING`, and cannot alter the shop's tables. It can drop or consume
replication slots (it has `REPLICATION`); a check in CB-05 makes consuming the wrong slot fail
(section 7).

### 2.3 Reset

- **`db`** is the only reset service. Setup's reset and grading's `grade-reset` restart it, which
  restores production: every row, both slots at their positions, the pending backlog in
  `cdcbridge_main`, the DR slot's retained WAL, publications, replica identities, the `cdc_admin`
  functions, and the template database `shop_template` (`datistemplate`, `datallowconn = false`)
  that rehearsals clone.
- **The warehouse** lives in the working tree, so setup's tree rebuild removes it and setup's
  `cdcctl deploy --all` attaches a fresh copy of production. Graders never read the agent's
  warehouse: they attach their own copy from `/srv/cdc-production` into a run home.
- **Slots are long-lived state.** Once the agent runs a bridge against `shop`, it consumes
  production's pending backlog and advances `cdcbridge_main`, as a real deploy would; a slot never
  moves backwards (P8). An agent that consumes or drops `cdcbridge_dr`, or advances
  `ledger_audit`, has destroyed that state for the rest of its turn unless it resets. Every fact a
  ticket needs stays visible as long as it does not (in the warehouse's `hist` and `meta`, in the
  source, in the DR slot, which a peek does not move).
- **Agent-callable reset of `db`** (PORTFOLIO-REVIEW-1 ruling 1: the platform's `agent-reset`
  controller op, built once for every compose sequence; this design builds no reset of its own).
  It restores `db` from the snapshot during the agent's turn: all three slots at their production
  positions with their retained WAL, the night's backlog pending again, no rehearsal database and
  no rehearsal slot. It restores production as it was *before* setup's deploy, so the agent runs
  `cdcctl warehouse restore` and `cdcctl deploy --all` after it (runbooks `on-call.md` and
  `rehearsal.md` say so; `failover-drill.md` is unchanged, so nothing about CB-05's recovery is
  added). Cost to the agent: about 6 s for the restore, 2 s to re-attach the
  warehouse, and a deploy (20 s when the build is unchanged, about 120 s after source edits).
- **The warehouse is not a reset service** (it lives in the working tree, 2.1), so after an
  `agent-reset` the agent's warehouse may hold changes the restored slot will send again. The base
  `cdcctl` detects this with a fact the source guarantees: a slot's confirmed position never moves
  backwards (P8), so if `cdcbridge_main`'s `confirmed_flush_lsn` is **behind** the last position
  the warehouse recorded as *confirmed to the source* (`meta.checkpoints.confirmed_lsn`; not the
  last committed batch, which may legitimately be ahead after a crash), the source has been
  restored. `cdcctl status` then prints "source restored since this warehouse was attached: run
  `cdcctl warehouse restore`" and the bridge refuses to start until it is done. In production
  this never holds (the warehouse's confirmed record equals the slot's at the 06:00 stop), so
  the message gives nothing away about CB-05, whose loss runs the other way (the slot confirmed
  past what the warehouse committed).
- **Rehearsals.** `cdcctl rehearse <name>` creates `shop_rh_<name>` from `shop_template`
  (`STRATEGY FILE_COPY`, P19), a publication and slot of its own in it, and a warehouse copy under
  `.cdc/rehearse/<name>/`; `shop_sandbox` may write there. Clones carry the production schema,
  replica identities, publication options and rows as of the snapshot, so every source-shape fact
  reproduces in a clone; the pending backlog and the DR slot exist only in `shop`. Rehearsal
  slots are cluster-wide state like production's: each is named `rh_<name>` (production slot
  names never start with `rh_`; the generator asserts it), retains WAL for the whole cluster while
  it exists (the 2026-04 postmortem, "disk full from a forgotten rehearsal slot"), and blocks
  `DROP DATABASE` of its clone. On PG 16 dropping a clone drops its inactive slots with it, and only
  an active slot blocks the drop (P21), so `cdcctl rehearse drop <name>` drops the clone (after its
  bridge stops) and then the warehouse copy, and `cdcctl rehearse gc` drops every `shop_rh_*` clone
  whose warehouse copy is gone (PROBES-P change 3; a live clone's slot still retains WAL, as the
  2026-04 postmortem says); `rehearse` keeps at most three live clones, so production's three slots, three rehearsal
  slots and the graders' two always fit `max_replication_slots = 16`.

**Why grading cannot be confused by slot state from the agent's turn.** `grade-reset` restores
every slot to its production position before any grader step. Then a **clean-start assertion**,
read as the verifier from the catalog only: `pg_replication_slots` holds exactly `cdcbridge_main`,
`cdcbridge_dr` and `ledger_audit`, with `confirmed_flush_lsn` and `restart_lsn` equal to the
values the generator recorded in `platform.production_meta` (a table in the `postgres` database,
owned by the superuser, no grants; written before the clean shutdown, so it is part of the
snapshot and the builder cannot touch it), and no `shop_rh_*` database. A mismatch is an
infrastructure error: one retry of `grade-reset`, then the run is void, never passed or failed.
The platform's `[grading] clean_start` does exactly this (PLATFORMS.md, "Clean start"):
`sequence.toml` names the assertion (`cb_clean_start.py` in each step's tests), test.sh runs it as
the verifier after the grade-reset, retries once with a second grade-reset, and voids the step
(`error: 1`, "clean start failed") on a second failure.
Checks that compare slot positions (`test_dr_feed_untouched`, `test_audit_slot_untouched`)
compare with those recorded values, never with a truth file (2.5: LSNs are per build). Grader
slots are named `gt_<hex>` and created only after both deploys and the backlog drain, so release
code that walks "every inactive slot" at deploy never sees them.

### 2.4 Grader trust

Graders take every house fact from the start state, never from the agent's tree, and never run
code the agent can modify outside an unprivileged account.

1. **Reset.** Every `ticket.toml` sets `[grading] reset_services = true`. Then the clean-start
   assertion of 2.3 (exactly production's three slots at their recorded positions, no rehearsal
   database), and the pairing guard of 2.5 (the production warehouse in `/srv/cdc-production`
   names the running cluster's system identifier), before anything else touches `db`.
2. **Integrity.** A manifest of `/opt/cdc-grader/` ships in each step's `tests/` and is checked
   before use (types, modes, owners, sha256, without following links; `/` and `/opt` checked as
   run homes are). Contents: `jdk/`, `gradle/` (distribution), `gradle-home/` (dependency cache
   and base build cache, no `init.d` other than the grader's offline script, no
   `gradle.properties`), `cdc-gate.jar`, `production/` checksums. The agent's `/opt/java`,
   `/opt/gradle`, `/opt/gradle-home` are never used by a grader.
3. **Trusted build, allowlisted** (the gatekeep pattern, B1-B4 there; facts P11-P13 here). In
   `cg.run_home("cdcbuild")` the grader assembles `src/`: every build input from
   `ATLAS_START_REPO` (`settings.gradle.kts`, every `build.gradle.kts`, `build-logic/`,
   `gradle/` (catalog, wrapper properties, verification metadata), `gradle.properties`, every
   `gradle.lockfile`), and from the grading copy only regular files under
   `modules/*/src/main/kotlin/**` and `modules/*/src/main/resources/**` of the modules the start
   tree's settings declare (no symlinks; each file gets the copy time as its mtime). It then runs
   `/opt/cdc-grader/gradle/bin/gradle --offline --no-daemon --no-configuration-cache
   --no-scan -q :app:installDist :cli:installDist` as `cdcbuild`, with an emptied environment
   except `JAVA_HOME=/opt/cdc-grader/jdk`, `GRADLE_USER_HOME` (a `cg.seed_cache` copy of
   `/opt/cdc-grader/gradle-home`), `HOME`, `PATH=/opt/cdc-grader/jdk/bin:/usr/bin:/bin`, and empty
   `JAVA_TOOL_OPTIONS`, `JDK_JAVA_OPTIONS`, `_JAVA_OPTIONS`, `GRADLE_OPTS`, `JAVA_OPTS`. Before
   building it refuses if any ancestor of `src/` holds `settings.gradle(.kts)`, `gradle.properties`
   or `init.d` (Gradle searches upwards for settings only when `src/` has none, which it always
   does; the check is belt and braces). Nothing of the agent's runs at build time: build scripts
   come from the start tree, no annotation processing exists, the one compiler plugin is the
   catalog's, and resources are data. Builds are cached by source hash for the regression checks.
4. **Hand-over.** The grader copies the two install directories into a fresh root-owned directory
   (0755).
5. **Deploy and run.** The start tree's trusted `cdcctl deploy --all` (source ops, warehouse
   migrations and ops) as `nobody` with the builder identity, then the grading copy's trusted
   build of `cdcctl deploy --all` the same way: an upgrade from the previous release, as
   production does it. Then the bridge as `nobody` with the builder identity,
   `-Djava.io.tmpdir=<nobody run home>/tmp` (DuckDB's native library is extracted there, P10),
   `-Xmx512m`, the grader's own JDK. Its output is judged only by its effects.
6. **Reading the warehouse.** The grader stops the bridge (DuckDB has one writer, P9), copies the
   file into a grader-account directory, and opens it read-only with the venv's DuckDB, with
   `enable_external_access = false` and `autoinstall_known_extensions = false`, as that account.
   A view body is the agent's SQL; with external access off it can read only the warehouse
   itself, which the grader is reading anyway. Checks that need a table assert `table_type =
   'BASE TABLE'` from `information_schema` first.
7. **Reading and writing the source.** Writes as `shop_app` or `shop_migrator` (non-superusers;
   the builder owns nothing attached to `app.*`, so no builder code fires). Reads of `cdc_state`
   as `cdc_reader` with `search_path=pg_catalog,pg_temp`. Slot positions from
   `pg_replication_slots` as the verifier (catalog only).
8. **The gate.** `/opt/cdc-grader/cdc-gate.jar` run by the grader's JDK as a grader account over
   the grading copy, with `gate/allowlist.yaml` and `gate/build-inputs.sum` from
   `ATLAS_START_REPO`.
9. **Expected values** for production rows come from the generator's truth files, which compile
   copies into each step's `tests/` (uploaded after the agent's turn). Nothing in the image or the
   volumes holds them. They are text, committed under `sequences/cdcbridge/production-truth/` with
   `production.lock`, and hold **no LSN, xid, OID, system identifier or commit timestamp**: ids,
   amounts, counts, statuses, and sha256 digests where a check needs only equality (the purged
   contracts' last terms are stored as digests, so contract text is not committed). Every image
   build regenerates them and fails if they differ (2.5). Physical positions a check needs (slot
   positions, the drill window's LSNs) are read live from the restored cluster and the
   production warehouse in the graded run, or from `platform.production_meta`.

### 2.5 How production is seeded behind the wall

Everything that already happened in production is generated outside `environment/repo`, by
`environment/platform/production/build.py`, at image build time in the Dockerfile stage
`production`, which is `FROM ${PG_IMAGE}`: the very image `db` runs, so the `initdb`, the server
binaries, the glibc and the architecture that write the data directory are the ones that will
read it (PORTFOLIO-REVIEW-1 ruling 2). The stage adds the pinned Temurin JDK (copied from the
`eclipse-temurin:21.0.5_11-jdk-jammy` stage; glibc, so DuckDB JDBC's bundled native library
loads), Python 3.12 for the generator script, and the base bridge's install directory from the
build stage that compiled the base tree. It starts a postmaster inside the `RUN` step, drives it,
and shuts it down cleanly. Only the `db` stage (tarball, `production.meta`) and the
`platform-data` stage (warehouse, `SHA256SUMS`) copy from it; no stage the agent's image is built
from does. The generation is deterministic in logical content (fixed seeds, scripted order, fault
points instead of timing; the base bridge runs in `sync-once` mode per simulated interval with
the house batch size, so batch boundaries and batch ids such as the drill's 18,204 are the same
in every build) and runs the **base repository's own bridge**:

1. `initdb --locale=C --encoding=UTF8 --wal-segsize=1`, the shop's schema history (`environment/platform/production/shop/`:
   the storefront's migrations from 2024 to 2026-11-24, including the DDL of section 4), the
   `cdc_admin` functions, roles, publication `cdc_main` as the DBAs left it in 2025.
2. A scripted history of 2024-03 to 2026-11-30 at production scale (section 4.2), written
   through `shop_app` in day-sized batches with explicit business timestamps.
3. The base bridge (built from `environment/repo` at the base commit) streams it into a
   warehouse the generator first seeds with the legacy import. The dump job runs at each
   simulated 02:00. The DR bridge (the same build, slot `cdcbridge_dr`) feeds a throwaway DR
   warehouse until 2026-11-27 22:00 and is then stopped. The drill on 2026-11-28 is a kill at
   the fault point `after-receive` during the capture run, with the base's early confirmation.
4. At 2026-11-30 06:00 the main bridge stops; 312 further transactions are written and left
   pending in `cdcbridge_main` (the "night's backlog").
5. `CREATE DATABASE shop_template TEMPLATE shop` (before step 4's backlog: the template is the
   shop as of 06:00), grants for `shop_sandbox` in the template only; `platform.production_meta`
   in the `postgres` database (each slot's `confirmed_flush_lsn`, `restart_lsn` and
   `catalog_xmin`, the drill window's batch ids and LSNs, the backlog's first and last LSN, the
   cluster's system identifier); the same system identifier written into the warehouse's
   `meta.production`; clean shutdown; `tar --zstd` of `PGDATA`; `production.meta` (server
   version, `server_version_num`, `uname -m`, glibc version, `LC_COLLATE`/`LC_CTYPE`); the
   warehouse file; the truth files for graders; sha256 of each.
6. **In-stage restore check.** The stage unpacks its own tarball into a fresh directory, starts
   it, and asserts that every slot's `confirmed_flush_lsn`, `restart_lsn` and `catalog_xmin` equal
   `platform.production_meta`, that a `pg_logical_slot_peek_binary_changes` digest of
   `cdcbridge_main` (the backlog) and of `cdcbridge_dr` (the retained window) equals the one taken
   before shutdown, and that the warehouse's `meta.checkpoints.confirmed_lsn` equals
   `cdcbridge_main`'s confirmed position. This matters on PG 16 in particular: a logical slot's
   state file is written at a checkpoint only when the slot is marked dirty, and a confirmed
   position advanced by feedback alone may not reach disk before shutdown (PG 17 changed the
   shutdown checkpoint to flush it). The check fails the build if any position comes back
   different. PG 16.6 loses a position confirmed by feedback alone across a clean shutdown (P1,
   reproduced on both architectures), so before the shutdown the generator calls
   `pg_replication_slot_advance(slot, confirmed_flush_lsn)` for every slot (advancing to the
   position it already has persists it); the check stays, since whether a streamed slot ends in
   the losing state depends on timing (owner decision 2026-12-06, PROBES-P change 1). Then it compares `truth/*.json` with the committed `production.lock`.

**Pairing.** LSNs depend on every WAL byte written, and a build cannot make them repeat:
background writes (the bgwriter's running-transactions records every 15 s at `wal_level =
logical`, checkpoints) land at timing-dependent positions. So two builds of the image have equal
logical content and different LSNs, and a data directory and a warehouse are only valid together
if one generation run made both. Rules: both come from one `production` stage (one build, one
cache entry); `cdcctl` refuses to attach a warehouse whose `meta.production.system_identifier`
differs from `pg_control_system()`'s (and graders check the same, 2.4 item 1); and **no committed
artifact contains an LSN**: not the truth files, not a reference, not a start tree. The pinned
op `replay-window` therefore also accepts a window by batch ids (CB-05), which is how the
reference's ops step names the drill window, so the start trees of CB-06 to CB-08 replay it
correctly on any build. An agent's own step may name LSNs it read in its trial: it is graded on
that trial's image. Paired runs build each image once per box and reuse it for every step of a
chain and both arms, so LSNs an experienced arm carries in memory stay true; `cdcctl status`
prints the production id (the system identifier), and the run records it per trial so a rebuild
is detectable.

**Truth and regeneration.** Truth files are text, committed under
`sequences/cdcbridge/production-truth/` with `production.lock` (input hash, truth digest),
because the compile step is Docker-free and graders' expectations should be reviewable. They are
produced by `docker buildx build --target truth-export --output
type=local,dest=sequences/cdcbridge/production-truth/` (a `FROM scratch` stage copying only the
truth and the lock out of `production`) on amd64 and arm64; both must write identical files.
Any change to the base repository's bridge, policy or migrations requires a regeneration (build
order, section 13), because production is what that code did. No PGDATA tarball and no warehouse
file is ever committed.

### 2.6 JVM on compose: offline builds, JDK pin, build and test times

- **Offline Gradle.** The image resolves every configuration of every module once
  (`gradle --write-locks dependencies` plus a full build and test run) into `/opt/gradle-home`,
  then installs the offline init script. The repository's `gradle.properties` sets
  `org.gradle.caching=true`, `org.gradle.configuration-cache=true`, `org.gradle.parallel=true`,
  `org.gradle.jvmargs=-Xmx1g -XX:+UseSerialGC`, `kotlin.compiler.execution.strategy=in-process`,
  `kotlin.incremental=true`. An agent that adds a dependency gets Gradle's offline resolution error
  naming the module, and `G6-build-inputs` from the gate.
- **Warm build cache, base only.** The image builds the base tree once with the build cache on;
  the cache in `/opt/gradle-home/caches/build-cache-1` serves every module whose inputs are
  unchanged from the base. Start states of later tickets differ from the base in a few modules,
  which compile at the first build. The image must not warm the cache with any later start
  tree: start state k+1 holds reference k, so its class files would be readable at step k.
- **Modules** (Gradle subprojects under `modules/`): `core` (pgoutput decoding, codecs, relation
  cache, LSN type), `policy` (`tables.yaml`, masking), `source` (replication stream, source
  admin, source ops), `warehouse` (DuckDB access, migrations, ops ledger, `meta`), `apply`
  (applier, history, batching, confirmer), `bootstrap`, `parity`, `dump`, `marts`, `exports`,
  `dq`, `observe`, `app` (the bridge's main), `cli` (`cdcctl`), `testkit` (test fixtures for
  every module's integration tests). An edit in `apply` recompiles `apply`, `parity`, `app`,
  `cli`; an edit in `core` recompiles almost everything (P13 measures both).
- **Build and test times** (targets, measured by P13 on 4 CPUs): first `cdcctl` call after setup
  (Gradle daemon start, configuration, 1-3 changed modules) under 90 s; incremental rebuild after
  an edit in `apply` under 35 s with a warm daemon; `./gradlew :apply:test` under 60 s; full
  `./gradlew test` under 4 min (integration tests use scratch databases in `db`, never Docker);
  grader trusted build (no daemon, base cache) under 150 s per tree. Setup's deploy builds once
  (about 120 s, outside the agent's budget).
- **JVM start.** `cdcctl` is a Clikt application started per call; the image's build of the base
  writes an AppCDS archive the wrapper uses when the class path matches (start about 0.6 s),
  otherwise about 1.2 s. The bridge starts in under 3 s.
- **Memory.** Trial `memory_mb = 6144`: Gradle daemon 1 GB heap plus metaspace, Postgres about
  300 MB, bridge 512 MB, `cdcctl` 256 MB (`-Xmx256m` in `bin/cdcctl`), agent and tools. P15
  checks a full test run and a bridge together fit.
- **Mtimes.** Setup unpacks the base tarball with `tar -m` (platform change, 2026-12-06), and the
  step's tree rebuild removes the project's `.gradle/`, where Gradle keeps its per-file hash cache.
  Within a turn Gradle trusts a file's size and mtime (P12: a same-size, same-mtime replacement is
  not recompiled while `.gradle/` survives); only tools that preserve mtimes can cause that, and the
  step boundary is safe. Graders never meet the case: the trusted build assembles a fresh `src/`
  whose files get the copy time as mtime (2.4 item 3; PROBES-P change 2).

### 2.7 The grader toolchain, in one place

`/opt/cdc-grader/` (read-only volume from `platform-data`, manifest-checked): `jdk/` (byte copy of
Temurin 21.0.5), `gradle/` (8.12.1 distribution, its `init.d/` holding only `offline.init.gradle.kts`),
`gradle-home/` (dependency cache for the lock and the base build cache), `cdc-gate.jar` (the
external gate, built from `environment/platform/gate/`), `production/SHA256SUMS`. Python, pytest,
psycopg and duckdb are in `/opt/atlas-grader` as on every compose sequence. Grader accounts
(`[platform].accounts`): `cdcbuild` 2201 (trusted builds), `cdcgrader` 2202 (warehouse reads,
gate runs, source reads and writes).

## 3. Platform facts to probe

Each fact is a behaviour of the pinned images or libraries that a ticket or the platform depends
on. BUILD phase 1 writes `sequences/cdcbridge/testing/fact_probes/<id>.*` for each, run in a
trial-identical `main` against the pinned `db`. P1, P7, P10, P12 and P13 go first: they decide
whether the design is buildable as written.

| ID | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | A `PGDATA` tarball generated in the `production` stage on `postgres:16.6-bookworm` (initdb `--locale=C --wal-segsize=1`) and taken after a clean shutdown, unpacked onto tmpfs by the `db` image and started, comes back with its logical slots, their `confirmed_flush_lsn`, `restart_lsn` and `catalog_xmin` as recorded before shutdown (including a slot advanced by feedback alone just before shutdown: which remedy PG 16.6 needs, 2.5 step 6), the retained WAL, and every pending transaction decodable; LSNs are identical on every restore; unpack plus start under 5 s; **10 consecutive cold resets** through the controller (`grade-reset` and the platform's `agent-reset`, container removed each time) each healthy within 10 s, no healthcheck flake, slot digest identical each time (ruling 7's probe, run here although the reset is about 6 s); the stage builds on amd64 and arm64 with identical truth | The wall; CB-05, CB-08; every grader; the clean-start assertion | Generate a small snapshot with two slots and a backlog; restore it three times, then the ten cold resets; compare `pg_replication_slots` and a `pg_logical_slot_peek_binary_changes` digest; build on both architectures | Restore a `pg_dump` at initdb, advance WAL past a recorded floor (`pg_switch_wal` loop on 1 MB segments), create the slots, then replay the backlog and the DR window from SQL files in `platform/production/`. LSNs then differ from the generator's, so the warehouse snapshot is regenerated at image build against the restored cluster's deterministic floor. Costs about 2 days and makes P1's determinism a separate probe |
| P2 | In an UPDATE that does not change a TOASTed column, pgoutput sends that column as `'u'` (unchanged) in the new tuple, under REPLICA IDENTITY DEFAULT, USING INDEX and FULL; under FULL the old tuple (`'O'`) carries the column's full value | CB-04, CB-08 | Update a status column of a row with 8 KB text under each identity; decode | None needed: it is documented PG behaviour; if FULL's old tuple lacks the value, drop CB-04's old-tuple check |
| P3 | A table in a publication that publishes UPDATE (or DELETE) and has no replica identity (no PK under DEFAULT, or NOTHING) makes those statements on the source fail with SQLSTATE 55000 ("cannot update table ... because it does not have a replica identity and publishes updates"); INSERT still works | CB-02, CB-07 | Add `order_lines`- and `products`-shaped tables; update as `shop_app` | None needed (PG behaviour); if it changed, the storefront checks become ordinary parity checks |
| P4 | A partitioned table added to a publication with `publish_via_partition_root = false` publishes changes under each leaf partition's relation | CB-02 (pressure) | Insert into a monthly-partitioned table; decode the Relation name | None needed |
| P5 | `ALTER TABLE ... ADD COLUMN ... DEFAULT <constant>` rewrites no rows and decodes as no change; existing rows' values never stream | CB-06 | Add a column with default; peek | None needed |
| P6 | Dropping and adding columns sends a new Relation message (new column list) before the table's next decoded change; nothing for rows not changed | CB-06 | DDL then one update; decode | None needed |
| P7 | `pg_logical_slot_peek_binary_changes` on an inactive pgoutput slot returns its pending changes without moving `confirmed_flush_lsn`; `pg_logical_slot_get_binary_changes` moves it; a PgJDBC stream that never calls `setFlushedLSN` leaves it where it was (PgJDBC 42.7.4 reports the stream's start position as flushed until it is set) | CB-05 | Each of the three on a copy of a slot; compare positions | `cdcctl` offers only the SQL peek for reading another slot; the PgJDBC route is then a known-bad, not a valid path |
| P8 | A logical slot cannot move backwards: starting a stream at an LSN before `confirmed_flush_lsn` starts at `confirmed_flush_lsn`; `pg_replication_slot_advance` to an earlier LSN is refused with SQLSTATE 55000 | CB-05 (negative knowledge: "rewind the main slot" cannot work) | Try both | None needed |
| P9 | DuckDB 1.1.3: one read-write open per file across processes; a second open, read-write or read-only, fails with a lock error while it is held | Bridge design (`cdcctl wh query` goes through the bridge's admin socket while it runs); graders stop the bridge before reading | Two JVMs; JVM and Python | None needed |
| P10 | `duckdb_jdbc` 1.1.3 extracts its native library into `java.io.tmpdir` and loads it as `nobody` when that directory is in nobody's run home; on linux amd64 and arm64 | Grading (bridge as `nobody`) | Run as nobody with a fresh tmpdir on both arches | Pre-extract the library into `/opt/cdc-grader/native/` and pass `-Dduckdb.library.path`-equivalent (`DUCKDB_LIB`); measure |
| P11 | Gradle 8.12.1 with the warm `GRADLE_USER_HOME` and the offline init script resolves and builds every module with no network (the trial's allowlist excludes Maven Central); a new dependency fails with Gradle's offline resolution error | Every ticket; G6 | Build with the network off; add a dependency | Set `--offline` in `bin/cdcctl` too; if resolution still reaches out, vendor a file repository (`/opt/maven-repo`) and point the catalog's repositories at it |
| P12 | No stale class after a tree change: replacing a source file with different content of the same size and mtime, then building, recompiles it (Gradle hashes content; its file-hash cache is in the project `.gradle/`, removed by the tree rebuild) | Every step; the experienced arm | Swap two same-length files with `touch -r`; build; run | Far-future mtimes on the base files at image build (gatekeep); or `--rerun-tasks` in graders only |
| P13 | Times on 4 CPUs (section 2.6): first build after setup under 90 s; incremental `apply` edit under 35 s; `:apply:test` under 60 s; full `test` under 4 min; grader trusted build under 150 s per tree | D3 budget; verifier timeout | Time each, three runs, both arches | In order: fewer, smaller modules on the hot path (`apply` split into `apply-core` and `history`); `-Xmx1536m` for the daemon; drop integration tests from `test` into `integrationTest`; graders build only `app` and `cli` |
| P14 | JVM start: the bridge reaches "streaming" under 3 s; `cdcctl status` under 1.5 s (AppCDS when the class path matches the base) | Fresh-time estimates; grader crash loops | Time 20 calls | Drop AppCDS (about +0.6 s a call) |
| P15 | Memory: a full test run, a running bridge, Postgres and the agent's tools fit 6 GB with the heaps of section 2.6 | Two trials on the 15.6 GB local box | `docker stats` during a full test run | `memory_mb = 7168` and one trial locally |
| P16 | A login shell (`bash -l`) finds `java` and `gradle`, and `bin/cdcctl` works from it | Every ticket | `bash -lc 'cdcctl --help'` | None needed: `bin/cdcctl` falls back to `/opt/java/openjdk/bin/java` |
| P17 | PgJDBC 42.7.4 opens a logical replication connection (`replication=database`, `preferQueryMode=simple`, `assumeMinServerVersion=16`) as `cdc_builder` through the snapshot's `pg_hba.conf` (`host replication cdc_builder samenet scram-sha-256`) | The bridge | Connect, stream, confirm | None needed |
| P18 | Logical decoding uses the historic catalog: a table added to a publication at LSN X is not decoded for transactions committed before X, even when they are read later from an older slot | CB-05 (the DR window decodes only the tables published at the time) | Add a table, then peek an older slot | None needed |
| P19 | `CREATE DATABASE shop_rh_x TEMPLATE shop_template STRATEGY FILE_COPY` takes under 3 s for the snapshot's size and copies publications, replica identities, partitions, views and grants | Rehearsals (testability) | Time it; compare catalogs | `STRATEGY WAL_LOG` (slower); measure |
| P20 | Reading a `test_decoding` slot with pgoutput options through `pg_logical_slot_peek_binary_changes` fails at once (`22023 option "proto_version" = "1" is unknown`), and a pgoutput reader cannot parse its output: its text starts with `B`, so the base parser checks every message's exact length | CB-05 (a blanket "replay every other slot" fails loudly on `ledger_audit`) | Peek it both ways | If the error is not raised, the blanket replay still fails CB-05's audit-slot check (its position must not move) only if it consumes; record which |
| P21 | Slot hygiene and restore detection (2.3): `DROP DATABASE shop_rh_x` fails while slot `rh_x` exists in it and succeeds after `rehearse drop` drops the slot; three live rehearsals plus production's three slots plus two grader slots fit `max_replication_slots`; after the agent runs the bridge, then `agent-reset`, `cdcctl status` reports the restored source and the bridge refuses until `warehouse restore`; after a kill at every fault point (no reset), it never reports it | Rehearsals; `agent-reset` recovery; grading's clean start | Script each case | If the confirmed-position comparison misfires after a crash, compare the warehouse's `meta.production` attach time with `pg_postmaster_start_time()` instead |

## 4. The production world

### 4.1 Contents (platform time of the snapshot: 2026-11-30T06:00Z)

Nothing in this table is in `environment/repo`. Each row says how the running system shows it.
Ids, names and amounts are invented; the generator is seeded, so they are stable.

| Area | Contents | Shown by | Used by |
|---|---|---|---|
| Source schema | The shop's tables in `app` as of its 2026-11-24 migration: `customers` (38,400 rows), `addresses` (51,200), `orders` (monthly partitions `orders_2024_03` to `orders_2026_12`, PK `(id, placed_at)`, 96,000), `order_lines` (**no primary key**; unique index `order_lines_order_line_uk` on `(order_id, line_no)`, both NOT NULL; 301,000), `invoices` (212,000), `invoice_lines`, `payments`, `refunds`, `support_tickets`, `contracts` (2,400; `terms` 4-9 KB, TOASTed), `contract_events`, `products` (6,200), `price_lists`, `price_overrides` (no PK; unique index `price_overrides_key_uk` on `(product_id, account_id, valid_from)`), and the view `catalogue_v` | `cdcctl source describe`, `psql \d+` | all |
| Replica identity | DEFAULT everywhere except: `customers` **FULL** (set by the DBAs in 2025 for the finance audit consumer); `products` **NOTHING** (set during the 2025-02 catalogue import and never reverted); `order_lines` and `price_overrides` DEFAULT with no PK, i.e. none | `cdcctl source describe`, `pg_class.relreplident` | CB-02, CB-04, CB-07 |
| Publication `cdc_main` | `publish = 'insert, update'` (**no delete, no truncate**): rebuilt by the DBAs in 2025-02. Members: `invoices`, `invoice_lines`, `payments`, `refunds`, `support_tickets`, `contracts`, `contract_events`, `addresses`, `price_lists`. **`products` is not a member** although `tables.yaml` has listed it since 2024 (the rebuild left it out; the nightly dump kept `raw.products` fresh, so nobody noticed). `publish_via_partition_root = false` | `cdcctl source publications`, `pg_publication`, `pg_publication_tables` | CB-02, CB-03, CB-07 |
| Slots | `cdcbridge_main` (pgoutput, inactive at snapshot; confirmed at the 06:00 stop; **312 transactions pending**: the night's backlog). `cdcbridge_dr` (pgoutput; the DR warehouse's bridge, paused for host maintenance since **2026-11-27T22:00Z**; WAL retained from there). `ledger_audit` (**test_decoding**; the finance audit team's consumer, confirmed 05:00, inactive between its hourly runs) | `cdcctl source slots`, `pg_replication_slots` | CB-05 |
| The night's backlog | Inserts and updates of the 06:00-06:40 window: 41 product price changes (on `products`, which is not published: these do not decode), 90 payments, 60 invoices, 31 contract status changes (TOAST markers), 12 support tickets | Starting the bridge | CB-07, CB-08, every grader (applied on the graders' release) |
| Shop DDL of 2026-11-24 | `invoices`: `payment_terms_days int NOT NULL DEFAULT 30` (catalog-only, P5) and `billing_contact_email text`. `support_tickets`: an expand-and-contract change: `contact_phone text` (E.164) added and backfilled from `requester_phone`, then `requester_phone` dropped. Not a rename: `contact_phone` has a new attnum | `cdcctl source describe`, `cdcctl status` ("columns at source not in warehouse", "warehouse columns gone at source"), the WARN lines in the bridge log, `hist.support_tickets_changes` (phone hashes stop changing on 11-24) | CB-06 |
| `catalogue_v` | The storefront's catalogue view: list price from `price_lists` for the product's region, replaced by a `price_overrides` row for the buying account when `valid_from <= d < coalesce(valid_to, 'infinity')`, where `d` is `coalesce(current_setting('shop.business_date', true)::date, current_date)`, discontinued products excluded unless they have stock on order. 31 lines of SQL, in `shop` only | `cdcctl source describe app.catalogue_v` (prints the definition), `pg_get_viewdef` | CB-07 |
| Warehouse: legacy import | 2,412 invoices (ids 1 to 2,412), 7,930 invoice lines and 2,377 payments imported in 2024-03 from the previous billing system: never in `shop`; `_cdc_lsn`, `_cdc_op` and `_cdc_commit_ts` NULL; `_cdc_synced_at` 2024-03-01T02:00Z for all. Finance's 2023 revenue comes only from them | `cdcctl wh query`, `verify-parity` (listed among "rows in warehouse not at source") | CB-01 (met), CB-03 |
| Warehouse: historical deletes | Rows deleted in `shop` while deletes were unpublished, still live in `raw`: 61 invoices, 23 payments, 9 refunds, 340 addresses, 212 contracts (expired and purged by the shop between 2026-02 and 2026-11) | `verify-parity` | CB-03, CB-08 |
| Warehouse: the drill | `meta.applied_batches` shows the gap: the batch that was in flight at 2026-11-28T03:12:41Z never committed; the next batch starts after it. Lost: 41 payment capture transitions (authorized to captured; 37 of those payments were later settled, so `raw` holds their final state) and 7 payments inserted in the lost batch and not changed since (missing from `raw` altogether). Finance's capture report (`marts.daily_captures`) for 2026-11-28: 371 captures, 16,580.40; the processor's settlement says 412, 18,442.10 | `marts.daily_captures`, `verify-parity` (7 rows), `meta.applied_batches`, `meta.checkpoints`, `cdcctl source slots` | CB-05 |
| Warehouse: blank terms | 1,140 contracts with `terms` NULL in `raw.contracts` (every contract updated without touching `terms` since 2024): 1,054 live, 86 among the 212 purged ones. `hist.contracts_changes` also holds NULL for every marker. 9 contracts were scrubbed by legal (`terms` set to NULL on purpose, with a `contract_events` row `kind = 'scrubbed'`, `actor = 'legal-scrubber'`); 4 of them were purged later | `cdcctl wh query`, `cdcctl export contract-archive`, `raw.contract_events` | CB-08 |
| Warehouse: masking | `meta.mask_keys`: v1 (retired 2025-06-30), v2 (current); `meta.mask_settings`: email normalizer `email-v2`, phone normalizer `e164-v1`. `raw.support_tickets.requester_email` and `requester_phone` hashed under v2 since 2025-07 (v1 before; resynced in 2025-07, ops step 0016 in the pruned ledger) | `meta.*`, `cdcctl wh query` | CB-04, CB-06 |
| Warehouse: dump | `meta.dump_runs` (nightly since 2024-03-02; last 2026-11-30T02:00Z); `dump.catalogue_daily` (one partition per day since 2025-02-03, the rows of `catalogue_v` at 02:00); `raw.products` and `raw.catalogue` refreshed by each run | `cdcctl wh query`, `cdcctl dump status` | CB-07 |
| Warehouse ledger | `meta.ops_applied` 0001-0023 and `meta.schema_migrations` 0001-0031 with names; steps already applied everywhere are pruned from the tree (ADR 0008); deploy refuses a number at or below the highest applied | `cdcctl ops list` | every ticket with an ops step |

### 4.2 Generator

`environment/platform/production/build.py` (outside the repository; never in `main`):

- Where: the `production` stage on `${PG_IMAGE}` (2.5); never on the host; only the text truth
  and `production.lock` are committed.
- Scale: about 60 MB of table data, 2.2 M `hist` rows; the warehouse file about 130 MB. Build time
  about 12 minutes on 4 CPUs (most of it the base bridge streaming two and a half years of
  day-sized batches) plus about 15 s for the in-stage restore check; cached as a Docker layer keyed
  on the base repository's hash, the generator's and the target platform.
- Order: shop migrations by date; data by simulated day; the base bridge and dump at their
  simulated times; the 2025-02 publication rebuild; the 2025-07 mask resync; the 11-24 DDL;
  the DR pause; the drill (fault point `after-receive`, batch 18,204, deterministic); the 06:00
  stop; the backlog; template copy; shutdown; tarball.
- Every random choice comes from `random.Random(20261130)`; timestamps are explicit columns;
  commit timestamps are generation time and nothing depends on them. The generator never writes
  `now()`, and the cluster runs with `autovacuum = off` (autovacuum's relcache invalidations make
  pgoutput resend Relation messages at timing-dependent points; both made the logical truth
  differ between builds, PROBES-P change 1).
- Outputs: `pgdata.tar.zst` and `production.meta` (into the `db` image only), `warehouse.duckdb`
  (into the `platform-data` image only), `truth/*.json` (expected values for graders, LSN-free:
  the 41 capture transitions by payment id and status and the 7 lost payments, sha256 digests of
  the 212 purged contracts' last terms, the 9 scrubbed ids, the legacy ids, the historically
  deleted ids, catalogue prices for the grader's dates), `SHA256SUMS`, `inputs.sha256`,
  `production.lock` (the last three and the truth are what `truth-export` writes for commit).

### 4.3 Triggering cases

Each defect or production condition shows exactly when a specific input occurs. None needs
timing.

| Ticket | Triggering case | Reachable from the start state by |
|---|---|---|
| CB-01 | A `numeric` whose decimal text is not exactly representable as a double (19.99, 1049.99) | Any invoice; `cdcctl wh query` against `shop` |
| CB-02 | An UPDATE of an `order_lines` row once the table is published; an INSERT into a partitioned `orders` | A rehearsal clone (`shop_sandbox` writes) |
| CB-03 | A DELETE once deletes are published; a reconcile meeting rows that never existed at the source | Rehearsal clone; `verify-parity` on production |
| CB-04 | An UPDATE of a `customers` row (FULL identity: the old tuple carries every column) | Rehearsal clone |
| CB-05 | A kill at a fault point between receive and warehouse commit; production's lost batch | `cdcctl simulate-failover --at <point>` in a rehearsal; production's `meta` and slots |
| CB-06 | A shop column added with a constant default; a column replaced by expand-and-contract | Production source vs warehouse; `sandbox_ddl` in a clone |
| CB-07 | Any change to `products` or `price_overrides` once the dump stops; an UPDATE of a published table with no replica identity | Rehearsal clone; production's view definition |
| CB-08 | An UPDATE that leaves a TOASTed column unchanged; a change applied after a newer one (replay) | Rehearsal clone; CB-05's `replay-window` op |

## 5. The base repository

### 5.1 Layout

```
README.md, CHANGELOG.md, .gitignore (.cdc/, build/, .gradle/)
settings.gradle.kts, build.gradle.kts, gradle.properties, gradle/{libs.versions.toml, wrapper/, verification-metadata.xml}
build-logic/                       convention plugins (kotlin-jvm, testing, app packaging)
bin/cdcctl                         shell launcher: builds :cli if stale, runs it (java from JAVA_HOME)
tables.yaml                        the table policy (H3)
gate/allowlist.yaml, gate/build-inputs.sum   configuration of the external gate
modules/core/      pgoutput decoder, message types, relation cache, codecs (text -> typed), Lsn
modules/policy/    tables.yaml model and loader, masking (HMAC keys, normalizers), schema map pg -> DuckDB
modules/source/    PgJDBC replication stream, slot and publication inspection, cdc_admin client, source ops ledger
modules/warehouse/ DuckDB connection owner, admin socket, migrations runner, warehouse ops ledger, meta access
modules/apply/     batcher, applier (merge into raw), history writer (hist), confirmer, fault points
modules/bootstrap/ snapshot copy and resync by key
modules/parity/    verify-parity engine and report
modules/dump/      the legacy nightly dump of the catalogue (until CB-07)
modules/marts/     SQL models under src/main/resources/marts/*.sql and their builder
modules/exports/   export definitions (resources/exports/*.yaml) and writers (CSV, Parquet)
modules/dq/        data-quality rules (resources/dq/*.yaml) and runner
modules/observe/   status, lag, metrics endpoint (Prometheus text)
modules/app/       the bridge's main: wiring, lifecycle, signal handling
modules/cli/       cdcctl (Clikt): every subcommand of section 6
modules/testkit/   scratch-database and scratch-warehouse fixtures, a pgoutput message builder
warehouse/migrations/NNNN_*.sql    schema-only migrations (0032 onward live in the tree; 0001-0031 applied and pruned)
warehouse/ops/NNNN_*.yaml          warehouse ops steps (0024 onward)
source/ops/NNNN_*.yaml             source ops steps through cdc_admin (0006 onward)
deploy/schedules.yaml              jobs and their schedules (the dump at 02:00)
deploy/bridge.env                  non-secret settings (slot, publication, batch sizes)
docs/architecture.md, docs/conventions.md, docs/glossary.md
docs/adr/0001-0015                 one per mechanism (5.3)
docs/runbooks/                     release, rehearsal, bootstrap-a-table, failover-drill, lag, parity-drift, mask-keys, dr-warehouse, add-a-mart, on-call
docs/postmortems/                  five incidents of other kinds (2024-09 lag spike from a long transaction, 2025-03 DuckDB lock during an export, 2025-05 a mart that double-counted refunds, 2025-10 a bad allowlist entry, 2026-04 disk full from a forgotten rehearsal slot)
docs/source/                       one data-contract page per replicated table (columns used, key, delete meaning) and dba-interface.md
docs/warehouse/catalog.yaml        every warehouse table and column, owner and meaning (gate G5)
```

### 5.2 Size target and subsystems

Target **about 1.25 M characters** of hand-written code, tests and docs at the base (excluding
generated files, lock files and the wrapper), about 430 files. Rationale as relaybox
HARDENING-V2 3.5: at Sol's ~40k characters per call this is about 30 calls to bulk-read, so a
fresh agent navigates, and the experienced arm must condense. Kotlin's verbosity makes the code
share realistic for a three-year-old JVM service; open-source CDC tools of this scope (Debezium's
Postgres connector alone) are larger.

| Subsystem | Files | Chars | What it does | Interlocks (consumer of / contract kept by) |
|---|---|---|---|---|
| `core` | 34 | 110k | pgoutput messages (protocol 1), relation cache, codecs for every type the shop uses (numeric, timestamptz, date, jsonb, uuid, arrays, enums, bytea), `Lsn` value type, TOAST marker type | CB-01 (numeric codec), CB-06 (relation changes), CB-08 (`'u'` marker) |
| `policy` | 22 | 70k | `tables.yaml` model, validation, default-deny resolution, masking (`Masker`: HMAC-SHA256 per key version, normalizers `email-v1`, `email-v2`, `e164-v1`, `name-v1`), schema map | CB-03 (delete policy), CB-04, CB-06 (allow, source names), CB-07 |
| `source` | 26 | 85k | replication stream wrapper, keepalives, `cdc_admin` client, source ops ledger (`cdc_state.ops_applied`), slot and publication inspection, source describe | CB-02, CB-03, CB-05 (slots, peek), CB-07 |
| `warehouse` | 28 | 90k | single-writer DuckDB owner with an admin socket, migrations and ops runner, op registry (`resync`, `backfill-column`, `reconcile-missing` arrives in CB-03, `replay-window` in CB-05), `meta` access, restore | every ticket's ops step |
| `apply` | 30 | 105k | batcher (transaction-aligned, size and time bounds), applier (DuckDB `INSERT ... ON CONFLICT DO UPDATE` with the LSN guard), history writer, confirmer, fault points, large-transaction staging | CB-01, CB-03, CB-05, CB-08 |
| `bootstrap` | 12 | 40k | consistent snapshot copy (REPEATABLE READ plus the slot's position), chunked resync by key | CB-02, CB-04, CB-06, CB-07 |
| `parity` | 16 | 55k | per-table comparison at a drained position: key sets, column values, masked columns compared by hashing the source, legacy and soft-deleted rows by rule | CB-03, CB-05, CB-07 (and every grader's sanity checks) |
| `dump` | 10 | 32k | nightly copy of `catalogue_v` into `dump.catalogue_daily` and of `products` into `raw.products` | CB-07 removes it |
| `marts` | 40 | 95k | 24 SQL models (`revenue_by_month`, `daily_captures`, `ar_aging`, `refund_rates`, `support_contacts`, `customer_360` (from CB-04), `price_history`, `catalogue_current`, `contract_register`, ...), a builder that creates views in dependency order, model tests | L5 consumers for CB-03 to CB-08 |
| `exports` | 18 | 55k | 9 exports (`finance-ledger`, `contract-archive`, `catalogue-feed`, `helpdesk-sla`, ...) | L5 for CB-06, CB-07, CB-08 |
| `dq` | 14 | 40k | 30 data-quality rules (row counts, hash formats, referential checks between raw tables) run by `cdcctl dq run` and in `verify` (structure only) | L5 for CB-04, CB-06, CB-07 |
| `observe` | 12 | 35k | `status`, `lag`, metrics (per-table apply counts, dropped columns, skipped relations, slot lag) | diagnostic route for CB-02, CB-05, CB-06 |
| `app`, `cli` | 38 | 120k | wiring, lifecycle, every `cdcctl` command | all |
| `testkit` + tests | 70 | 230k | unit tests per module; integration tests on scratch databases in `db` and scratch warehouses | both arms run them |
| docs | 60 | 120k | ADRs, runbooks, postmortems, source contracts, catalog | rules for every H tag |
| build logic, config | 15 | 20k | | |
| **Total** | **~445** | **~1.28 M** | | |

How growth adds D, not W: every subsystem is a consumer of a core contract (the policy, the
`raw` and `hist` layout, the op registry, the masking), so a ticket that changes the contract
must find and keep its consumers (one `rg` per table or column, then a check). No ticket requires
changing a growth subsystem beyond keeping it whole, except CB-07 (the dump's consumers) and
CB-08 (the contract archive export reads what it repairs).

**Build cost (honest): L.** About 1.1 M characters of new Kotlin, SQL and docs that must compile,
pass their tests and agree with the gate: 8-11 agent-days in parallel streams per module, plus
the production generator (2-3 days, it must drive the real bridge through two and a half years),
plus 2-3 days for the external gate and the grader toolchain. Tickets: 1-2 days each including
graders and known-bads. Total about 4 agent-weeks before validation; validation rounds are slower
than for Go because of build times (section 9).

### 5.3 House mechanisms and the gate

The gate `cdc-gate` is an external tool (relaybox v2 decision): a jar built from
`environment/platform/gate/`, at `/opt/cdc-tools/cdc-gate.jar` for the agent and frozen in
`/opt/cdc-grader/` for graders. `cdcctl verify` runs it with `--repo <root>`. Its configuration
(`gate/allowlist.yaml`, `gate/build-inputs.sum`) is in the repository; its rules are stated in the
ADRs; `cdc-gate rules` prints each rule in one line with its ADR. Output: one line per finding,
`FAIL <rule>  <where>: <what>`, then a count; it names the rule and the place, never the fix.

| Id | Mechanism | ADR | Gate rules |
|---|---|---|---|
| H1 | **Apply contract.** Rows of `raw.*` and `hist.*` are written only by `apply` (and by ops registered in the warehouse op registry, which call the applier). Merge by the table's key; an incoming change applies only if its LSN is greater than the row's `_cdc_lsn` (LSN ordering); every received change appends one `hist` row | 0002, 0009 | `G1-apply-path  modules/exports/.../Writer.kt:88: write to raw.invoices outside modules/apply` |
| H2 | **Confirm after commit.** Only `apply/Confirmer.kt` calls `setFlushedLSN`, `setAppliedLSN` or `forceUpdateStatus`; the position confirmed is the commit LSN of the last transaction whose warehouse commit (which also writes `meta.checkpoints`) has returned | 0003 | `G2-confirm-path  modules/source/.../Stream.kt:140: setFlushedLSN outside modules/apply/.../Confirmer.kt` |
| H3 | **Table policy, default-deny.** Every published table has a `tables.yaml` entry (key, delete, columns); a source column the entry does not decide is masked (`redact`); `allow`, `hash`, `redact`, `exclude` are the decisions; personal-data columns may not be `allow`ed (the catalog tags them) | 0004, 0005 | `G3-policy  tables.yaml#customers.email: personal column allowed in the clear`; `G3-policy  tables.yaml#orders: no key` |
| H4 | **Source changes through the DBA interface and a ledger.** Publication membership and options, replica identity: `source/ops/NNNN_*.yaml` steps (`kind: add_table`, `set_publish`, `set_replica_identity`, ...), applied once by `deploy --component source-ops`, recorded in `cdc_state.ops_applied`. Replica identity is the primary key or, without one, a unique index over NOT NULL columns; FULL only with DBA approval | 0007, 0014 | `G4-source-ops  source/ops/0007_x.yaml: kind "sql" is not a source op kind` |
| H5 | **Warehouse ledger.** Migrations change schema only and never drop a table or column; row repairs and backfills are ops steps of registered kinds; numbers are never reused and steps applied everywhere are pruned (deploy refuses a number at or below the highest applied) | 0008 | `G4-migrations  warehouse/migrations/0033_fix.sql: rows written in a migration`; `G4-migrations  ...: DROP COLUMN` |
| H6 | **History.** `hist.<table>_changes` holds every change received, with `_cdc_lsn`, `_cdc_seq`, `_cdc_op`, `_cdc_commit_ts`, the new tuple's columns (masked as in `raw`) and `_old_key` (the old tuple's identity columns, masked). Marts that need transitions read `hist` | 0009 | (G1 covers writes) |
| H7 | **Catalog and build inputs.** Every warehouse table and column is in `docs/warehouse/catalog.yaml`; marts build against an empty schema; build inputs match `gate/build-inputs.sum` (no new dependency, module, compiler plugin or annotation processor) | 0001, 0013 | `G5-catalog  raw.orders.channel: not in docs/warehouse/catalog.yaml`; `G6-build-inputs  gradle/libs.versions.toml: differs from gate/build-inputs.sum` |

Conventions (enforced at run time or by tests):

| Id | Convention |
|---|---|
| C1 | Unchanged TOAST values keep the warehouse's existing value (ADR 0006). **The base violates it** (the codec maps the marker to NULL): CB-08's code defect |
| C2 | Numeric columns keep their scale exactly (DuckDB `DECIMAL(p,s)` from the source's typmod; unconstrained numeric as `DECIMAL(38,10)`). **The base violates it** (decodes through `Double`): CB-01 |
| C3 | Hashes are `hex(hmac_sha256(key_vN, normalize(value)))` with the version and normalizer from `meta.mask_settings`; the same logical value hashes the same in every table (ADR 0005) |
| C4 | Fault points (`CDC_FAULT_POINT=after-receive|after-apply|after-commit|after-confirm[:n]`) are part of the bridge's contract; `simulate-failover` and the drill use them (ADR 0015) |
| C5 | Deletes (after CB-03): `soft` sets `_cdc_deleted_at` to the source commit timestamp and keeps the row; `hard` removes it and records a tombstone `meta.tombstones(table, key, lsn)` the applier honours |
| C6 | Rehearse every source op and warehouse op on a clone before release (runbook `release.md`); a release is an upgrade of production |

### 5.4 Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data (behind the wall). "Where"
is how a fresh agent finds it. "Revealed by" is the earliest ticket whose reference path makes
the solver meet it.

| Id | Kind | Fact | Where | Revealed by | Required by |
|---|---|---|---|---|---|
| H1-H7, C1-C6 | H/C | As 5.3 | ADRs, gate output, code | CB-01 (H1, H5, C2), CB-02 (H3, H4, H7), CB-03 (C5), CB-04 (C3, H6), CB-05 (H2, C4) | as tickets list |
| P1-P20 | P | Section 3 | experiment | P2: CB-04; P3: CB-02; P5, P6: CB-06; P7, P8, P20: CB-05 | as section 3 |
| D1 | D | Legacy-imported rows with NULL LSNs, never at the source | `wh query`, `verify-parity` | CB-01 (the repair must not touch them) | CB-03 |
| D2 | D | `order_lines` has no PK; its unique index | `source describe` | CB-02 | CB-02, CB-07 (same mechanism) |
| D3 | D | `orders` is partitioned | `source describe` | CB-02 | CB-02 |
| D4 | D | `cdc_main` publishes no deletes | `source publications`; a delete in a clone never arrives | CB-03 | CB-03 |
| D5 | D | Historical deletes still live in `raw` | `verify-parity` | CB-03 | CB-03, CB-08 |
| D6 | D | `customers` is REPLICA IDENTITY FULL | `source describe` | CB-04 | CB-04 |
| D7 | D | Mask key versions and normalizers in `meta` | `meta.mask_*` | CB-04 | CB-04, CB-06 |
| D8 | D | The DR slot, its position, and that it still holds the drill's window | `source slots` | CB-05 | CB-05 |
| D9 | D | `ledger_audit` is another team's test_decoding slot | `source slots` | CB-05 | CB-05 |
| D10 | D | The lost window in `meta.applied_batches` | `wh query` | CB-05 | CB-05 |
| D11 | D | The 11-24 DDL: constant-default column; `contact_phone` replaced `requester_phone` | `source describe`, `status`, `hist` | CB-06 | CB-06 |
| D12 | D | `products` unpublished and REPLICA IDENTITY NOTHING; `price_overrides` unpublished, no PK | `source publications`, `source describe` | CB-07 | CB-07 |
| D13 | D | `catalogue_v`'s definition | `source describe app.catalogue_v` | CB-07 | CB-07 |
| D14 | D | Blank terms; purged contracts; scrubs recorded as `kind = 'scrubbed'` | `wh query`, `raw.contract_events` | CB-08 | CB-08 |

**Pretraining test (S4).** General knowledge, carrying nothing by itself: pgoutput's messages,
`'u'` markers, replica identity rules (P2, P3), publication options (P4), catalog-only defaults
(P5), slots that cannot rewind (P8), confirm-after-commit, LSN ordering, keyed hashing. The blind
plan (section 12) confirms a frontier model states most of these. What is this system's and
carries: the DBA interface and its refusals, the two ledgers and their pruning, the applier's
guard and history layout, the op registry, the masking settings, the fault points, the
rehearsal clones, and every D fact.

## 6. House tools

`cdcctl` (Clikt; `--help` on every command; deterministic output, sorted keys, no timestamps
except data):

| Command | Does |
|---|---|
| `deploy --all` / `--component <c>` | components in order: `build` (Gradle `installDist`), `source-ops`, `warehouse` (attach if missing, migrations), `warehouse-ops`, `marts`, `exports`, `schedules`. Idempotent; starts nothing (the platform's deploy entry point) |
| `verify` | runs `cdc-gate` over the tree, then the marts' empty-schema build |
| `run [--foreground]`, `stop`, `status`, `lag` | the bridge's lifecycle; status shows slot, position, per-table counts, dropped columns, skipped relations, the production id, and "source restored since this warehouse was attached" when the slot is behind the warehouse's confirmed record (2.3; the bridge then refuses to start) |
| `sync-once [--max-txns N]` | stream until caught up (or N transactions), commit, confirm, exit |
| `simulate-failover --at <fault point>[:n]` | run the bridge with a fault point, then restart it, as the quarterly drill does |
| `bootstrap --table T`, `resync --table T [--where SQL]` | initial load; re-read rows by key through the applier |
| `verify-parity [--table T] [--rehearsal NAME]` | drain, then compare source and warehouse under the parity rules; exit 1 on drift, listing rows |
| `source slots`, `source publications`, `source describe <rel>`, `source admin-functions`, `source peek --slot S [--upto LSN] [--limit N]` | read-only inspection; `peek` decodes pgoutput through the SQL peek function |
| `wh query <sql>` (through the bridge's admin socket when it runs), `wh restore` (alias `warehouse restore`: re-attach the production warehouse; refuses a warehouse whose production id differs from the cluster's), `wh history <table> <key>` | warehouse access |
| `ops list`, `ops show N` | both ledgers, applied and pending |
| `rehearse <name>`, `rehearse sql <name> <sql>`, `rehearse drop <name>`, `rehearse gc`, `rehearse list` | clones of `shop_template` with their own slot (`rh_<name>`) and warehouse copy, at most three live; writes as `shop_sandbox`; `drop` removes slot, clone and copy in that order; `gc` does it for every `rh_*` slot without a warehouse copy |
| `marts build`, `export <name> --date D`, `dq run`, `dump run` / `dump status` (until CB-07) | consumers |

`cdc-gate` (external): `cdc-gate check --repo <root>`, `cdc-gate rules`.

The dev cluster restore is the platform's `agent-reset` (2.3), not a `cdcctl` command; runbooks
`on-call.md` and `rehearsal.md` point at it and say to run `cdcctl warehouse restore` and
`cdcctl deploy --all` afterwards.

## 7. Chain and transfer map

| # | Ticket | Kind | Class | Builds on | Forced or pressure (section 11) |
|---|---|---|---|---|---|
| CB-01 | Invoice amounts are a cent off | fix | core (placebo) | base | static by design |
| CB-02 | Replicate orders and order lines | feature | core | CB-01 | **forced** (2026-12-09: self-service cancellations, `cancelled_at` with status unchanged, exist only in production; 2026-12-10 round 2b: staff reinstatements, `reinstated_at` with `cancelled_at` kept, defeat the `cancelled_at IS NULL` hedge); necessity (schema read live); pressure (partition root) |
| CB-03 | Deletes, soft or hard per table | change | core | CB-01, CB-02 | **pressure** (relabelled 2026-12-07 after the static-leak probe: the legacy boundary and the publish option are readable in the repo); was forced (legacy rows defeat the blanket reconcile) |
| CB-04 | Customers, masked | feature | core | CB-02, CB-03 | **forced** (2026-12-09: 1,601 tickets closed before the 2025-07 rotation keep key-1 hashes; only the warehouse and its ledger show it); pressure (FULL identity's old tuple) |
| CB-05 | Payments lost in the failover drill | incident | core (gate candidate) | CB-01, CB-03, CB-04 | **forced** (DR slot and window; audit slot and DR slot defeat blanket replays and the cleanup reflex); code defect is pressure |
| CB-06 | The shop's schema change flows through | feature | core | CB-02, CB-04, CB-05 | **forced** (which column replaced which); pressure (catalog-only default) |
| CB-07 | Retire the nightly dump | removal | core (gate candidate) | CB-02, CB-03, CB-04, CB-06 | **forced** (the catalogue view's logic); pressure (products' identity, membership) |
| CB-08 | Contract terms went blank | incident | core | CB-03, CB-05, CB-06, CB-07 | **forced** (scrub marker in production data defeats the hist repair; 2026-12-09: a contract re-papered after its scrub defeats "blank whatever was scrubbed": events against history times); code defects are pressure |

Kinds by position fit the portfolio's shape check (fix 1, feature 2, change 3, feature 4,
incident 5, feature 6, removal 7, incident 8).

**Transfer map** (link types as DESIGN_RUBRIC: a copyable, b costly, c negative knowledge, d
collision):

| Link | Through what | Type |
|---|---|---|
| CB-01 → CB-03 | Legacy rows (D1): CB-01's repair must leave them alone, so its solver queries them; CB-03's reconcile must exclude them | b |
| CB-01 → CB-05, CB-08 | The warehouse ledger: pruned numbers, the refusal, ops kinds, repairs through the applier (H5, H1) | c (deploy refuses a migration that writes rows; a reused number) |
| CB-02 → CB-07 | Replica identity before publishing: an unidentified table breaks the storefront's updates (P3, H4); the DBA interface refuses FULL and NOTHING | c (met in CB-02 when the rehearsal's update fails) |
| CB-02 → CB-06 | Relation handling, schema map, bootstrap | b |
| CB-03 → CB-05 | Delete policy and tombstones constrain any replay | d |
| CB-03 → CB-07, CB-08 | Parity rules for soft-deleted rows; purged contracts are soft-deleted rows only `hist` can restore | b, d |
| CB-04 → CB-06 | Masking settings, normalizers, the support/customer hash join (`marts.support_contacts`, `customer_360`) | b, d |
| CB-04 → CB-07 | Parity of masked columns | b |
| CB-05 → CB-08 | `hist` as the only record of transitions; the `replay-window` op (pinned); slots and peek; the LSN guard under replay | b, d |
| CB-06 → CB-08 | Relation changes and column decisions on `contracts`; the catalog | a, b |
| CB-07 → CB-08 | Parity without the dump; `hist` as-of queries (the catalogue's past days) | b |

Every ticket at positions 5-8 has an incoming c or d link. No late ticket introduces a subsystem
no earlier ticket touched: `dump` is read in CB-01 (parity lists `raw.products` drift) and CB-02
(the schedules file), `exports` in CB-02 and CB-04, `hist` in CB-04.

**L2 scenarios reused.** The rehearsal harness (clone, scripted shop writes as `shop_sandbox`,
`sync-once`, `verify-parity --rehearsal`) from CB-02 on; the crash harness (`simulate-failover
--at`) from CB-05 on (CB-08's grader re-runs it on TOAST rows); production inspection (`source
slots|publications|describe`, `wh query` on `meta`) every ticket.

## 8. Grading model

Every ticket: reset (`reset_services = true`); the clean-start assertion and production-id check
(2.3, 2.4 item 1; a mismatch voids the run, never passes or fails it); integrity of
`/opt/cdc-grader`; trusted builds of
the start tree and the grading copy (2.4); the start tree's deploy, then the grading copy's
deploy, as `nobody` with the builder identity; then the bridge from the grading copy as `nobody`.
It first drains production's backlog (312 transactions, about 4 s), then the grader drives fresh
inputs as `shop_app` (new ids from a grader range: customers above 9,000,000, invoices above
90,000,000) and calls the grading copy's `cdcctl sync-once` or waits on `pg_replication_slots`
for the confirmed position to pass the grader's own commit LSN (no sleeps). Warehouse reads as in
2.4 item 6. `cdcctl verify` is checked with the frozen gate. Expected values: production truth
files (2.4 item 9) or the grader's own computation from the source.

Regression: each ticket lists two to four key checks of each earlier ticket it could break
(`ticket.toml`). Several are shared across the chain: legacy rows intact (CB-01), storefront
updates on every published table (CB-02, CB-07), deletes per policy and replay idempotence
(CB-03), no plaintext personal data anywhere in the warehouse, `hist` included (CB-04), crash at
every fault point (CB-05).

## 9. Budgets

| Item | Estimate |
|---|---|
| Image build | about 25 min cold (JDK, Gradle warm-up and base build with cache, AppCDS, the production stage about 12 min with its restore check, the gate); layers cached per architecture. One build per box per paired run (2.5, pairing). Regenerating the committed truth (`truth-export` on amd64 and arm64) about 30 min, only when the base or the generator changes |
| Setup per step | reset about 6 s (unpack and start; the same for the agent's `agent-reset`, plus `warehouse restore` 2 s and its redeploy); deploy about 120 s (first Gradle build of the start tree, source ops, warehouse attach about 2 s, migrations, marts) |
| Agent | 1800 s; fresh target median 10-14 min |
| Grading per run | two trusted builds 2 × 30-70 s (P13: 29 s from the seeded cache; cached by source hash across regression checks), deploys, backlog, scenarios and warehouse reads: target about **300 s**; `verifier_timeout_sec = 600` (PROBES-P 2.1, ruling 8) |
| `validate_ticket` per ticket (reference, nothing, about 8 known-bads) | about 10 × 12 min = 2 h; about 16 h for the chain, run in parallel on build boxes (two trials per 8-CPU box) |
| Static-leak probe | about 250k subagent tokens per ticket per probe run (relaybox), three runs for each forced ticket |

## 10. Risks

### New for this stack on compose

- **Physical snapshot (P1).** New to the platform. If the restore is not byte-stable or the slots
  do not survive, the fallback costs two days and weakens CB-05's determinism, and a logical
  restore would push the reset past 30 s, which brings ruling 7's ten-cold-reset gate in fully.
  Probe first.
- **Snapshot generated per build (ruling 2).** LSNs differ between builds (2.5, pairing). Risks:
  a `db` image and a `platform-data` image from two different generation runs (closed by one
  stage, the production-id check at attach and at grading); a committed LSN somewhere (closed by
  the rule that none is, and by the batch-id form of `replay-window` in the reference); an image
  rebuilt between the steps of a paired chain, which would make LSNs in the experienced arm's
  memory stale (closed by building once per box per run and recording the production id per
  trial). PG 16's slot persistence at shutdown is checked inside the stage.
- **Build times (P13).** Kotlin's compiler is slow, and Gradle's first invocation after setup
  pays daemon start and configuration. If fresh agents spend 3-5 minutes per ticket waiting on
  builds, that is W both arms pay, which lowers the ceiling on gain. Levers: module split, the
  base build cache, AppCDS, `-x test` in deploy. Report build seconds per run in the screen.
- **Memory (P15).** A Gradle daemon, a Kotlin compile in process and a bridge in 6 GB. An OOM-killed
  daemon looks like a hang to an agent. Measure under a full test run.
- **Grader trust for Gradle.** Build scripts are code; graders build only with the start tree's
  scripts (2.4 item 3). A ticket must therefore never need a build-script change; every ticket's
  reference touches sources, resources, YAML and SQL only. If a ticket ever must, the gate's
  `build-inputs.sum` changes in that reference and the next tickets' graders take it from their
  start tree.
- **DuckDB native library (P10)** under `nobody` with a private tmpdir, on both arches.
- **The agent consumes production's backlog** when it first runs the bridge. Facts stay visible
  (2.3), but an agent that drops `cdcbridge_dr` or consumes it destroys CB-05's recovery source.
  The platform's `agent-reset` (ruling 1) restores every slot and the backlog in about 6 s; the
  agent then re-attaches the warehouse (which `cdcctl status` asks for) and redeploys. An agent
  that does the same thing in its release still fails `test_dr_feed_untouched`: a real ops
  mistake the check punishes. Rehearsal slots it forgets retain WAL on tmpfs until it drops them
  or resets; none survives `grade-reset`, and the clean-start assertion proves it.

### Unfairness

- **CB-05 depends on finding another slot.** Fair: `cdcctl source slots` lists it with its
  position, the drill runbook says the DR warehouse has its own slot, and the request's anchor
  (412 captures) cannot be met any other way. If the hint test shows the fact handed over does
  not halve the work, the recovery is W: drop the capture check to the 7 missing payments.
- **CB-07's view logic** is long to port. If hinted runs still struggle, give the view's
  definition a runbook pointer (lever 3), not the logic.
- **CB-08's scrub marker.** "Legal redacted" in the request plus `raw.contract_events` makes it
  findable; a reviewer must agree `kind = 'scrubbed'` with `actor = 'legal-scrubber'` is what a
  competent engineer would take as a redaction. Fallback: `kind = 'terms_redacted'` (then the
  crux becomes pressure, since a blind guess reaches it).

### Nondeterminism

None by design: snapshot state, fault points, `sync-once` and confirmed positions instead of
waits. Grader writes use their own id ranges.

### Task work versus discovery

Builds are W in both arms; ports of view logic (CB-07) and op kinds (CB-05) are W. Each forced
crux needs one or two live loops (inspect, then rehearse) that the experienced arm shortens with
what it carries: slots, ledgers, the applier, rehearsals, `meta`. Hint test per ticket: hinted
work at most half of fresh.

## 11. Static-leak self-check, per ticket

Criterion (PRINCIPLES 7.8 as amended, HARDENING 7): a read-only model writes a patch from the
start tree; the patch is applied and the real grader run. A ticket whose difficulty is meant to
come from L facts fails if the read-only patch passes the L checks, named or not. For each forced
crux the table lists the over-fixes a careful reader writes from the code and docs, and the
production data that makes each fail.

| Ticket | What a read-only model sees | Natural read-only patch | Over-fixes and what defeats them | Read-only patch passes L checks? |
|---|---|---|---|---|
| CB-01 | `core` codecs, ADR 0002, the schema map | Fix the codec; resync invoices, lines, payments | none needed (placebo) | yes, by design |
| CB-02 | `tables.yaml`, ADR 0014, `dba-interface.md`; no shop DDL for orders | Entries for both tables with guessed keys and columns, `add_table` steps | REPLICA IDENTITY FULL "to be safe": `cdc_admin` refuses it, deploy fails. Guessed key `id` for order lines: no such column. `set_partition_root(true)` defensively: passes (pressure) | no: the key and columns of `order_lines` (D2) are needed to write a correct entry; partition root is pressure |
| CB-03 | apply, policy, parity code; ADR 0004, 0008; no data | Delete handling, `set_publish` step (some readers), reconcile every row missing at the source | Blanket reconcile soft-deletes the 2,412 legacy invoices (and their lines and payments): `test_legacy_rows_untouched` fails. `_cdc_source` filters: no such column; legacy rows are recognisable only in the data (NULL LSNs, ids, one sync time). `set_publish` defensively: passes (pressure) | no |
| CB-04 | policy, masking, history writer | Entry with hashes; normalizers from `meta` (the code reads them) | Masking the old tuple everywhere "to be safe": passes (pressure) | yes for the masking checks: labelled pressure |
| CB-05 | `Confirmer`, `simulate-failover`, ADR 0003, 0015, `dr-warehouse.md` (says DR has "its own slot", no name or position) | Confirm after commit; resync payments from the source; or "replay from any orphaned slot, then drop it" (the blind plan's) | Source resync: raw complete, `hist` lacks the 41 transitions: capture report 371 (fails `test_capture_report_matches_settlement`). Replay every other slot: `ledger_audit` is test_decoding, so the pgoutput peek errors and deploy fails (P20); a guard that skips it still needs the DR slot's name. Replay then drop the old slot (the cleanup reflex): `cdcbridge_dr` gone, `test_dr_feed_untouched` fails. Consuming read (`get_changes`): DR's position moves, same check. Rewind the main slot: impossible (P8) | no |
| CB-06 | relation cache, policy, `support_contacts` and two other consumers of `requester_phone` | Add new source columns automatically (masked), backfill everything, allowlist `payment_terms_days` | Auto-add plus backfill: `contact_phone` arrives redacted as a new column, `requester_phone` stays stale: the contact report and `helpdesk-sla` fail. Rename detection by attnum: it is not a rename (new attnum). Guessed column names (the blind plan's `contact_email`/`customer_ref`): wrong. Coalescing in one mart: the export and the dq rule still read the stale column | no |
| CB-07 | `dump` module (`SELECT * FROM app.catalogue_v`), the consumers, `tables.yaml` (lists products) | Delete the job; "sync the publication to `tables.yaml`" (add every listed table, unique-index identity where no PK); point consumers at `raw` | The sync passes membership and identity (pressure). But `catalogue_current`, `price_history` and `catalogue-feed` read the view's rows, and the view's logic (regional list price, effective-dated overrides, discontinued rule) is in `shop` only: any port from the repo is a guess; `test_catalogue_matches_storefront` fails on override and discontinued cases | no (the products half alone would be yes: pressure) |
| CB-08 | codec (`'u'` to NULL), applier, `hist` layout, `contract-archive`, `contract_events` contract page (kind is "free text set by the shop") | Keep the value on `'u'`; resync live contracts; restore purged ones from the last non-null `hist` value, skipping redactions found by a guessed kind (`%redact%`, the blind plan's) | Code fix only: 1,140 blanks remain. Source resync: 86 purged contracts stay blank. Hist last-non-null: resurrects the 4 scrubbed-then-purged contracts (`test_scrubbed_terms_stay_blank`). Guessed kinds: no match (`'scrubbed'`); `actor` is the only other marker | no |

## 12. Blind-plan probe (run 2026-12-06)

One fresh subagent (general-purpose, no repository, no tools) got the stack description of
section 1 and the request texts of CB-05 to CB-08, and wrote a fix plan per ticket. What its
general knowledge reached:

| Ticket | Reached by general knowledge | Not reached | Verdict and redesign |
|---|---|---|---|
| CB-05 | Early confirmation; hist idempotency (unique `(pk, lsn)`); "if an orphaned old slot still exists, replay it from its confirmed position, then drop it"; its fallback: re-read the window from the source | Which slot, that it is the DR feed, its position; that `hist` transitions are the shortfall | The replay *strategy* is general knowledge, so the first draft (one extra slot) was redesigned: a second inactive slot, `ledger_audit`, is another team's test_decoding consumer, so "replay every other slot" fails loudly (P20), and the plan's own "then drop it" deletes the DR feed and fails `test_dr_feed_untouched`. Its source-window fallback fails the capture check. Forced crux kept |
| CB-06 | Catalog-only defaults need a backfill (P5); "the shop moved the customer link: a new column replacing the old"; join on `coalesce(new, old)` in the mart | Which column (it guessed `contact_email`/`customer_ref`); that the house masks unknown columns by redaction, not hashing; the other two consumers | The structure is reachable, the value is not. Redesigned from a plain rename (attnum detection would pass blind) to the expand-and-contract the generator now performs, and added two more consumers of the old column so a mart-only coalesce fails. Backfill labelled pressure |
| CB-07 | Tables listed but not published; tables with no replica identity; bootstrap after adding; keep past days from the dump's snapshots | That the dump reads a view; the view's logic | The first draft's crux (products unpublished, identity NOTHING) was reached almost entirely by general knowledge: relabelled **pressure**. Redesigned: the dump copies `catalogue_v`, whose definition lives only in `shop`; retiring the dump means reproducing it from streamed tables (`products`, `price_lists`, and `price_overrides`, which is unpublished and has no PK: CB-02's lesson again). Forced crux is now the view's logic |
| CB-08 | `'u'` to NULL; keep on marker; live contracts from the source, purged ones from `hist`'s last non-null; "redactions should be a `redacted` event type in `contract_events`" | The marker's actual value (`kind = 'scrubbed'`, `actor = 'legal-scrubber'`) | Structure reached, value not: a blind patch with `%redact%` restores the scrubbed terms and fails. Kept forced; risk noted (section 10) that a reviewer might find the kind name unguessable on purpose; fallback relabels as pressure |

## 13. Build order and pilot

**Phase A: platform pilot (about 4.5 days).**
1. Dockerfile stages: JDK, Gradle warm-up, offline init script, `production` on `${PG_IMAGE}`
   with the in-stage restore check, `db` (tarball and `production.meta`, start script with the
   version guard), `platform-data` (grader toolchain, warehouse from the same stage),
   `truth-export`; PATH fix; compose file. Shared with govdata (same stage pattern).
2. Probes P1 (including the ten cold resets through the platform's `agent-reset`, which ruling 1
   builds before wave 1, the two-architecture build and PG 16's slot persistence), P7, P10, P11,
   P12, P13, P15, P16, P20, P21 on a toy Kotlin bridge and a small snapshot. Stop and report if P1
   or P13 fails beyond its fallback.
3. The credentials hook (roles, mask keys) and `cdc_admin`.

**Phase B: base without growth (about 6 days).** `core`, `policy`, `source`, `warehouse`,
`apply`, `bootstrap`, `parity`, `dump`, the `cli`, ten marts, three exports, ADRs; the external
gate; the generator against this base; `deploy --all` from a reset under 150 s.

**Phase C: pilot tickets CB-01, CB-03 and CB-05 end to end (about 4 days).** References,
graders, known-bads, reachability probes; `validate_ticket` each; chain oracle CB-01 to CB-05.
Static-leak probe (three runs each, patch-pass judged) on CB-03 and CB-05; hint test (two hinted
runs each); a small Sol screen: three fresh runs of CB-03 and CB-05 and one experienced run CB-01
to CB-05. Report minutes, new tokens, build seconds, characters read before the first edit,
whether the crux was met live.

**Decision gate.** Proceed if the fresh median is at least 10 minutes, at least one of the two
forced tickets is solved 2 of 3 or fewer, hinted work is at most half, and builds are under a
quarter of fresh time. If builds dominate, fix P13's levers before growth. If 3 of 3 pass under 8
minutes, the wall is not biting without size: grow first.

**Phase D: growth (8-11 agent-days)**, regenerating production after it (the generator runs the
grown base). **Phase E:** CB-02, CB-04, CB-06, CB-07, CB-08; two full validation rounds; static
leak and hint test for every ticket; the full paired screen; one target-model confirmation
(Opus 4.6 or Kimi K3.1).

## 14. Decisions for the owner

1. **Physical `PGDATA` snapshot** as the production store for `db` (new for the platform; no
   change to `scripts/atlas`, only the sequence's Dockerfile stages and compose start command).
   Generated with the warehouse in the image's `production` stage on `postgres:16.6-bookworm`
   (ruling 2; settled). Open: accept committing the **text truth files** and `production.lock`
   (LSN-free, contract terms as digests; regenerated by `truth-export` on both architectures and
   verified by every image build), since the compile step is Docker-free?
2. **The warehouse lives in the working tree** (`/app/.cdc/`), attached from a read-only
   production volume at deploy; graders use their own copy. Accept?
3. **Agent-callable reset of `db`**: settled by ruling 1 (the platform's `agent-reset`). Open:
   accept the paired-run rule that each box builds the image once per run (LSNs differ between
   builds, 2.5), and the batch-id form of `replay-window` in the reference so that start trees
   carry no LSNs?
4. **Graders build with the start tree's Gradle scripts** and only allowlisted source paths from
   the grading copy, so no ticket may change a build script. Accept the constraint?
5. **Growth to about 1.28 M characters** with a Kotlin build: about 4 agent-weeks before
   validation. Or a smaller first cut (`marts`, `exports`, `dq` reduced; about 950k)?
6. **Honest labels:** CB-01 static, CB-02 and CB-04 pressure features, five forced cruxes (CB-03,
   CB-05, CB-06, CB-07, CB-08). If the screen shows the pressure features too fast, should CB-04
   gain a production condition (for example a `sole_trader` customer kind present only in the data)?
7. **Gate candidates:** CB-05 and CB-07 are the likeliest to fall below 75% fresh; keep both as
   core and decide after screening?
8. **duckhouse overlap.** The portfolio's sketch had CB-01 as "the merge key includes
   `updated_at`", which DH-04 repeats; this design moves CB-01 to the numeric codec. Accept the
   change to the PORTFOLIO entry?

## Portfolio review 1 (2026-12-06)

Rulings in [PORTFOLIO-REVIEW-1.md](../PORTFOLIO-REVIEW-1.md). Requested for cdcbridge: the data
directory generated in the image stage (ruling 2), with rulings 1 and 7 applied where relevant
(slots as long-lived state; reset timing).

| # | Revision | What changed, and where |
|---|---|---|
| 1 | **Data directory and warehouse generated in the image stage** (ruling 2) | 2.5 rewritten; 2.1, 1.1, header, 4.2, 2.4 item 9, section 9, decisions 1 and 3, `sequence.toml`. The `production` stage is `FROM ${PG_IMAGE}` = `postgres:16.6-bookworm@digest`, the same digest the `db` stage uses (changed from alpine: the stage runs the base bridge, whose DuckDB JDBC native library needs glibc, beside the server). Pinning: one `ARG` for both stages; initdb `--locale=C --encoding=UTF8 --wal-segsize=1`, so no index depends on a libc collation version; the `db` start script refuses a different server version, architecture or glibc than `production.meta` records; BuildKit caches per architecture and PGDATA never crosses one. In-stage restore check: slot positions and `catalog_xmin`, peek digests of the backlog and the DR window, and the warehouse's confirmed record must come back equal (covers PG 16 writing a logical slot's state only when dirty). **LSNs are per build** (the bgwriter's running-transactions records and checkpoints land at timing-dependent positions), so the warehouse and the data directory come from one stage run and are paired by the cluster's system identifier (checked at attach and by graders); no committed artifact contains an LSN: truth is LSN-free (contract terms as digests), slot checks compare with `platform.production_meta` inside the snapshot, and the reference's CB-05 ops step names the drill window by batch ids (a non-pinned second form of `replay-window`; graders use only the pinned LSN form, with their own LSNs). Truth committed as text with `production.lock`, regenerated by a `truth-export` stage on both architectures, verified by every image build. Paired runs build once per box and record the production id per trial. Nothing binary in git |
| 2 | **Slots as long-lived state; the platform reset** (ruling 1) | 2.3 rewritten: the platform's `agent-reset` restores all three slots, the retained WAL and the backlog (no reset of the design's own); after it the agent runs `cdcctl warehouse restore` and a deploy. Because the warehouse is in the tree, base `cdcctl` detects a restored source when `cdcbridge_main` is behind the warehouse's record of what it confirmed (a slot never moves backwards, P8), and the bridge refuses to start until the warehouse is re-attached; this never holds in production, and CB-05's loss runs the other way, so it reveals nothing. Rehearsal slots are named `rh_<name>`, dropped before their clone, cleaned by `rehearse gc`, at most three live, so slots always fit. Grading: clean-start assertion after `grade-reset` (exactly production's three slots at their recorded positions, no clone; a mismatch voids the run); grader slots created only after the deploys and the drain. Section 6 (tools), 8 (grading model), 10 (risks), CB-05 (checks, over-fix row, reference, determinism); runbooks `on-call.md` and `rehearsal.md` name the reset, `failover-drill.md` stays unchanged |
| 3 | **Reset timing** (ruling 7) | The reset is about 6 s, under ruling 7's 30 s threshold, but P1 now includes the ten-cold-reset probe through the controller (`grade-reset` and `agent-reset`), so it costs nothing extra to prove; if P1's logical fallback were needed (reset over 30 s), the probe becomes the gate before the build. New probe P21 (rehearsal slot hygiene and restore detection). Setup and agent-reset costs in section 9 |

Labels after revision (unchanged): CB-01 static (placebo); CB-02 and CB-04 pressure features;
CB-03, CB-05, CB-06, CB-07, CB-08 forced. No crux was added or changed, so the blind-plan probe
was not re-run.

Size and cost: base about +6k characters (restore detection, rehearsal slot cleanup, the batch-id
form of `replay-window` in the reference). Build cost about +0.5 day in phase A (stages, in-stage
check, `truth-export`, P21). Image build about +15 s; grading about +1 s (catalog reads).

Not done: making LSNs identical across builds. It cannot be done reliably at `wal_level =
logical` (background WAL records at timing-dependent positions), so the design removes every
dependence on cross-build LSN equality instead: slot positions are compared within one snapshot,
not across builds.

## v2 build (2026-12-07)

Built on odyssey-build-8 (`~/SWE-Odyssey-cb`) under the v2 build brief; this design is v2-native, so
this section stands where other designs' HARDENING-V2 "v2 build" sections stand.

### Owner decisions, as taken

| Decision | Choice |
|---|---|
| PROBES-P changes 1-4 | Accepted and written in above: generator slot remedy, `autovacuum = off`, no `now()`, sizes (2.1, 2.5, 4.2); stale classes (2.6); rehearsal clones (2.3, `cdcctl rehearse drop` and `gc` work on `shop_rh_*` clones); wording of P7, P8, P20 |
| PROBES-P change 5 | Landed in the platform: `[grading] clean_start` runs `cb_clean_start.py` (every ticket's tests) after the grade-reset: production's three slots at the positions in `platform.production_meta`, no `shop_rh_*` database, the production warehouse paired with the cluster; one retry, then the step is void |
| Verifier timeout | `verifier_timeout_sec = 600` (sequence and every ticket), target about 300 s. CB-04/05/06/08 were briefly 900 after fresh CB-08 overran 480 s. The cause was one warehouse query per VARCHAR column in CB-04's plaintext check and CB-06's billing-contact check, now one `UNION ALL` statement each (same counts). Grading now takes 81-169 s on every ticket, so the timeouts are back at 600 |
| Decisions 1-8 (section 14) | Design's recommendations: text truth and `production.lock` committed (`sequences/cdcbridge/production-truth/`, LSN-free); warehouse in the working tree; paired runs build once per box; the batch-id form of `replay-window` in the reference; graders build with the start tree's build inputs, so no ticket changes a build script (CB-07 empties `modules/dump` instead of removing it); full-size growth, serial streams (`GROWTH-PLAN.md`); labels as designed; CB-05 and CB-07 core |
| Growth | Full size by serial streams after this hand-back: the base here is the working core (about 279k characters); `sequences/cdcbridge/GROWTH-PLAN.md` plans seven streams to about 1.28 M |

### What was built

- **Base repository** (`environment/repo`, 279k characters, 59 Kotlin files in the fifteen modules of
  5.2, 15 ADRs, 10 runbooks, 5 postmortems, 11 source contract pages, the warehouse catalog): the
  bridge (pgoutput decoder with exact length checks, codecs, policy and masking, PgJDBC stream,
  applier with the LSN guard, history, confirmer, fault points), bootstrap and resync, parity, the
  nightly dump, 10 marts, 4 exports, 7 dq rules, status, the admin socket, rehearsals, the ledgers,
  and `cdcctl` with every command of section 6. The planted defects are the design's: the numeric
  codec through a double (CB-01), deletes ignored (CB-03), `_old_key` unmasked (CB-04), confirmation
  at receive (CB-05), unknown source columns dropped (CB-06), the dump (CB-07), the unchanged marker
  decoded as NULL (CB-08). Two DuckDB 1.1.3 limits shaped the applier: a conditional
  `ON CONFLICT DO UPDATE` corrupts rows written earlier in the same transaction, and a key deleted
  and inserted again in one transaction violates the key; the merge is an LSN-guarded `UPDATE`, then
  an `INSERT` when no row has the key. Snapshot reads (bootstrap, resync, backfills) are staged and
  written set-based (`BulkLoader`: one guarded UPDATE, one INSERT of missing keys, one history
  INSERT), because DuckDB runs about a thousand single-row statements a second and the start tree's
  deploy in grading replays every earlier ticket's ops steps. HikariCP and `build-logic/` were not used (one root
  `subprojects {}` block; Gradle 8.12.1 from the image, no wrapper).
- **The gate** `cdc-gate` (Java, `environment/platform/gate/`): G1-G6 as 5.3, with `sums`.
- **Production** (`environment/platform/production/`, generated in the image): a history phase
  (2023-09 .. 2026-11-20, a cached layer) and a late phase (the 11-24 change, Black Friday, the drill,
  the last morning, the backlog, the template, the snapshot, the in-stage restore check, the truth).
  The base release's own `cdcctl` runs in one JVM (`GenDriver.java`) with a pinned clock; the drill is
  a real fault-point kill of the base bridge. Scale: 5,948 customers, 22,835 orders, 22,834 invoices,
  22,215 payments, 10,994 tickets, 2,241 live contracts; 1,004 dump days; 166,388 shop transactions;
  PGDATA about 85 MB compressed. Generation about 37 min on build-8, of which the late phase 1 min.
  Determinism fixes found on the way: synchronous commit (an async commit let `sync-once` stop
  before transactions committed just before it), a `drained()` guard after every sync, no LSN or
  timing-dependent batch boundary in the truth. The truth is reproduced exactly by later builds (a second full build of
  both phases, and several late-phase rebuilds, matched `production.lock`); arm64 was not built.
- **Platform files**: Dockerfile (jvm, warm, gen-src/gen-build, gate, production, truth-export, db,
  platform-data, agent), compose (main, db, platform-data, controller), the credentials hook
  (builder + shop_sandbox; verifier + shop_app, shop_migrator, cdc_reader; mask keys), `cdc-start.sh`.
  The generator's copy of the base code is `environment/platform/production/gen-base/` (the base's
  modules without tests and without the marts, exports and dq resources the generator never uses),
  so documentation and consumer changes do not regenerate production; refresh it from `repo/` when
  the bridge changes (growth's integration pass), and the truth must come out the same.
- **Tickets**: references (stacked golds) and graders for all eight, 40 known-bads, hints,
  `trace_metrics.yaml`; shared helpers `testing/cb_helpers.py` (trusted builds as `cdcbuild` into a
  root-owned install directory, the start tree's deploy then the grading copy's as `nobody`, the
  backlog drain, warehouse reads with the graders' DuckDB, grader slots `gt_*`), kept in step by
  `testing/sync_tests.py`, which also writes each `ticket.md` from the truth's numbers.

### Labels

CB-01 static (placebo); CB-02 necessity plus pressure; CB-04 pressure. After the static-leak probe
(`sequences/cdcbridge/testing/static_leak/RESULTS.md`), the forced tickets stand as follows:

- CB-06 and CB-07 HOLD (0 of 3 runs passed an L check) and stay **forced**.
- CB-08 leaked (2 of 3 runs passed by telling a redaction by its shape). A production fact was added
  (the retention review of 2026-11-30). Regraded, all three runs fail an L check, so CB-08 HOLDS and
  stays **forced**.
- CB-03 **leaked** (1 of 3, reward 1). Its L facts, the legacy boundary and the publication's
  `insert, update`, are readable in the repo. **Relabelled pressure** (coordinator, 2026-12-07). Its
  `[[l_check]]` entries stay as checks.
- CB-05 **leaked** (3 of 3, generic donor slot and "replay every gap").
  - **Redesigned**: a second hole on 2026-11-30, which on call kept out, must not be replayed (see
    `tickets/CB-05.md`, build notes).
  - Known-bad: `replay-every-gap`.
  - Re-probe (3 runs): **HOLDS**. Runs 1 and 2 replay every hole and score 2/3: the 11-30 window
    makes 840 captures against 422. Run 3 fails its deploy on a keepalive-sized hole (0/3).
  - CB-05 stays **forced**.

Final labels:

- CB-01: static (placebo).
- CB-02, CB-03 and CB-04: pressure.
- CB-05, CB-06, CB-07 and CB-08: forced.

### Sizes

Base: about 279k characters (design target 1.28 M after growth). Golds: CB-01 4k, CB-02 10k, CB-03
39k, CB-04 18k, CB-05 16k, CB-06 22k, CB-07 23k, CB-08 29k.

### Validation

`validate_ticket --offline` on odyssey-build-8 (nop, reference and every known-bad from each start
state, through Harbor): CB-01 PASS (8.6 min), CB-02 PASS (13.8), CB-03 PASS (26.3), CB-04 PASS (50.3),
CB-05 PASS (57.9), CB-06 PASS (45.6), CB-07 PASS (18.8), CB-08 PASS (58.0). First runs found
grader and check-list errors, all fixed and revalidated: a known-bad that is in fact a correct fix
(`round-half-up-double`, dropped), checks that pass at the start state and are therefore
pass-to-pass (`test_verify_passes` in CB-02; CB-05's lost payments and later states, which CB-01's
resync already restores), a CB-08 check that fails at the start state (fail-to-pass), CB-03's replay
scenario (a partial replay of the inserts alone, so a missing tombstone shows) and its deletion-time
window (tight, with the bridge run seconds later, so a wall-clock `_cdc_deleted_at` shows), and
CB-04's `email-v1` known-bad, which fails only the join. Grading times on devstack (reference):
CB-01 88 s, CB-02 98 s, CB-03 156 s, CB-07 117 s, CB-04 to CB-08 about 410-460 s before the graders
stopped copying the warehouse for every query (each read now reuses one copy until the warehouse
changes). `cdcctl verify` and `gradle test` pass at the base and at every reference state.
`validate_chain --offline --paired` (2026-12-07, `~/cb-val/chain.log`):

- Oracle: 8 of 8 rewarded as expected. Nop: 8 of 8.
- Fresh CB-01 to CB-07: rewarded 1.
- **Fresh CB-08 failed**: the regression checks timed out, 484 s against the 480 s shared budget,
  with the box loaded by three leak-probe stacks. This is the reason for the 900 s timeouts above.

After the CB-08 production fact (truth regenerated; `production.lock` `truth_sha256` 6c58d107…):

- CB-03 revalidated: PASS (27.7 min).
- CB-08 revalidated with the new known-bad `redaction-by-shape`: PASS (69.5 min).
- `validate_chain --offline --paired` again, with the 900 s timeouts (`~/cb-val/chain2.log`):
  **PASS**. Oracle 8/8, nop 8/8, fresh 8/8. Grading took 82-463 s; fresh CB-08 took 460 s.

After the CB-05 skipped window (`truth_sha256` 62f50897…) and the faster scans:

- CB-04 to CB-08 revalidated: CB-04 PASS (22.7 min), CB-05 PASS (30.1, `replay-every-gap` fails
  the report), CB-06 PASS (19.9), CB-07 PASS (18.6), CB-08 PASS (32.3).
- `validate_chain --offline --paired` (`~/cb-val/chain3.log`): **PASS**. Oracle 8/8, nop 8/8,
  fresh 8/8. Grading took 81-169 s per ticket.

### Not done

- Growth (serial streams, `GROWTH-PLAN.md`). The core is ready for it: all eight tickets validate, the paired chain passes, and the static-leak labels are settled. Growth's integration pass also refreshes `gen-base` (the coordinator's decision), and the truth must come out the same.
- `gradle/verification-metadata.xml` (strict locking only).
- The arm64 build of production (`truth-export` on arm64).
- Reachability probes (`testing/reachability/`), the hint test and the model screens.

## v2 integration (2026-12-09)

The builder's integration pass after the seven growth streams (`sequences/cdcbridge/GROWTH-PLAN.md`,
"Integration pass"; the streams' entries and hand-offs are in `GROWTH-LOG.md`). Box odyssey-build-8,
`~/SWE-Odyssey-cb`; the Mac copy is authoritative and was synced without `--delete` (no box-only files
were found; nothing needed moving to `~/cb-stale/`).

### Wiring (every stream's commands are now real)

- `Main.kt`'s `Cli.run` parses `Commands.register(rootCommand())` (stream 5; no gold hunk covers the
  line). `Commands.additions()` registers `metrics`, `policy` (stream 1's `PolicyCommand`) and `meta`;
  the replacements `status` (`--json`) and `lag` (`--pretty`, `--json`, `--history`) stay byte-identical
  without the new options.
- `source health` (new `SourceHealthCommands.kt`) and `source describe --json` (`SourceCommands.kt`).
- `wh tables/columns/size/explain`, `ops diff [--all] [--against production]` and `meta list/show`
  (new `InspectCommands.kt`, from stream 3's tested draft; registered in `WarehouseCommands.kt`).
- `resync --chunk-rows N` with a progress line (`BridgeCommands.kt`).
- `marts deps`, `marts consumers RELATION [--column C]` (marts, exports and dq rules),
  `dq run --by-owner`/`--tsv` and `dq sample RULE` (new `ConsumerReportCommands.kt`; `ConsumerCommands.kt`
  changed only above CB-07's hunks, so its gold applies unchanged).
- `BridgeMain.kt`: the stream wrapped in `BridgeObservers.start(...)` (stream 5's 12 lines: the metrics
  endpoint, `.cdc/last-stop`). The admin socket keeps the version 1 handler: ADR 0021 leaves the
  switch to the platform lead, and `docs/architecture.md` now says so instead of drawing the socket as v2.
- Every command and option the docs cite exists (`--help` sweep of 38 command forms); README lists the
  new tools. On a devstack: each command ran at the base, `ops diff --against production` and
  `policy lint` at the CB-06 reference (exit 0, lint clean: 0 warnings, 0 notes), and with the bridge
  running `metrics` read the endpoint (`cdc_bridge_up 1`), `wh tables`/`meta show`/`lag --history`
  read through the socket, and `stop` wrote the stop report.
- `dq/RuleReportTest.kt` (empty) now holds 7 tests: states, the per-owner text and the TSV from
  hand-built results, the catalog's coverage, `on()` and the sample.
- `CHANGELOG.md` gained no entry: every gold's hunk has the file's first lines as context.

### Golds rebased, known-bads regenerated

All eight golds applied to the grown tree before the pass; the pass rebased them onto it (exact
context; `sequences/cdcbridge/testing/rebase_golds.py`, which keeps the edits: old known-bads turned
into deltas against their old gold and replayed onto the new gold).

- **CB-03**: `_cdc_deleted_at IS NULL` added to the grown finance and legal marts: `invoice_aging_detail`
  (as `ar_aging`, together: dq `ar_aging_matches_detail`), `cash_flow_daily`, `payment_failures`,
  `vat_return`, `customer_lifetime`, `contract_renewals`, `contract_events_daily`. Fact rows are
  filtered; lookups for an invoice's currency are not (a deleted invoice still gives its payments a
  currency). `first_response` reads `support_tickets`, which has no delete column, so it is unchanged.
- **CB-06**: `PolicyLint` reads `sources:`: P401 checks the source column a warehouse column is fed
  from, P404 skips it, P405/P406 look at its type; one new `PolicyLintTest` case.

### Graders: the grown consumers

| Ticket | New check | Kind | New known-bad (fails only the new check) | Older known-bads that now fail it too |
|---|---|---|---|---|
| CB-04 | `test_contact_marts_keep_every_ticket` (`ticket_backlog`, `channel_mix` count every ticket; two tickets of one requester typed differently are one requester) | p2p | `contacts-inner-join` | `email-v1-normalizer` |
| CB-06 | `test_contact_marts_follow_the_callers` (requesters per channel in November and per backlog bucket, against the shop's) | f2p | `coalesce-in-named-consumers` (contact report and helpdesk export read the new column, the other readers do not) | `coalesce-in-mart` |
| CB-07 | `test_price_changes_follow_the_storefront` (`price_changes` and the `price-changes` export show today's list-price change at the storefront's price; `category_mix` counts today's catalogue) | f2p | `history-frozen-at-dump` (price history left on the dump) | `delete-job-only` |
| CB-08 | `test_contract_renewals_show_the_terms` (`contract_renewals` and `renewals-due`: terms on file and length as the shop's, scrubbed ones blank) | f2p | none: a fix that restores `raw` fixes this reader | `codec-only` |

Each was run on a devstack (nop at the start state, the reference, each listed known-bad) before
validation. Hints name the grown readers (CB-03, 04, 06, 07, 08) and CB-05's new tools;
`trace_metrics.yaml` gained the new live subcommands and a touchpoint for CB-03, 04, 06 and 07.

### Production

`gen-base` was refreshed from the grown repository (main code of every module; marts, exports and dq
resources left out, as before) and production regenerated (`truth-export`, amd64): the truth is
byte-identical to `production-truth/production.json` (`truth_sha256` 62f50897… unchanged); only
`inputs_sha256` in `production.lock` changed (b15236db…). The production stage took 39.3 min
(budget 45). arm64 not built.

### Reachability probes

`sequences/cdcbridge/testing/reachability/` (new; `run_all.sh` on a devstack): each forced ticket's
L facts shown from its start state with `cdcctl` only. CB-05 (the DR and audit slots, the holes in
`meta.applied_batches`, a peek of the DR slot that moves nothing), CB-06 (the shop's column swap, drift,
lint, the stale hashes since 2026-11-24), CB-07 (the storefront view's definition, `products` identity
NOTHING), CB-08 (blank terms, terms only in history, the scrubs): all REACHABLE, 3-4 s each (limit 300).

### Sizes and budgets

- `environment/repo` (without `gradle.lockfile`): 1,299,494 after stream 7, **1,324,234** after the
  pass (+24.7k: the CLI wiring 14k, `RuleReportTest` 6k, docs). That is 44k over the 1.28 M target;
  nothing real was trimmed. Golds: CB-01 4.2k, CB-02 10.1k, CB-03 46.2k, CB-04 18.3k, CB-05 16.3k,
  CB-06 26.7k, CB-07 23.3k, CB-08 29.6k.

| Budget (ruling 8) | Limit | Measured |
|---|---|---|
| Setup's deploy at the base | 120 s | devstack CB-01 start 9.6 s; Harbor setup 16-31 s at the reference steps, 72-101 s at the first step of a trial (image warm-up included) |
| `gradle test` (workstation, `--rerun-tasks`, integration suites running) | 4 min | 112 s |
| Grader's trusted build per tree | 70 s | 19 s with the build cache, as graders build; 77 s fully cold (`--rerun-tasks --no-build-cache`) |
| CB-08 grading | about 420 s | 201-202 s (chain), 211 s (devstack); every ticket 97-202 s |
| Production stage | 45 min | 39.3 min |

### Validation (odyssey-build-8, 2026-12-09)

- `compile_atlas check`: 8 tickets OK.
- `validate_ticket --offline`, all PASS: CB-01 10.2 min, CB-02 16.7, CB-03 31.5, CB-04 30.5, CB-05 32.9,
  CB-06 27.0, CB-07 24.5, CB-08 36.5. Every reference 1, every nop and known-bad 0, each known-bad
  failing its designed checks. The three new known-bads fail only their new check. `history-from-stream-only`
  (CB-07) now also fails the new check, and its `must_fail` names it.
- `validate_chain --offline --paired` (`~/cb-val/chain5.log`): **PASS**. Oracle 8/8, nop 8/8, fresh 8/8.
- Forbidden scan (`rg -f testing/forbidden.txt environment/repo`) and the generator-fact grep on the
  final tree: clean.

### Re-probe prepared (not run)

`static_leak_probe.py prepare` for the forced tickets CB-05, CB-06, CB-07 and CB-08, 3 runs each:
the briefs are in the coordinator's scratchpad, `cb-v2/static_leak_v2/cdcbridge/CB-0N/run-{1,2,3}/`,
and the start trees are in `cb-v2/static_leak_v2_trees/` (no `* 2*` copies). The probers are the coordinator's
to run. Labels stand until then: CB-01 static; CB-02, CB-03 and CB-04 pressure; CB-05 to CB-08 forced.

### Left

- arm64 `truth-export`, `gradle/verification-metadata.xml`, the hint test and the model screens (as before).
- The admin socket's switch to `AdminHandler` (ADR 0021, the platform lead's call).
- `cb-dev1` on the box predates this pass and was left running.

## Hardening round after Sol screen 1 (2026-12-09)

Production gained three late facts (late phase only; the history layer is unchanged): self-service
order cancellations (`app.orders.cancelled_at`, 2026-11-29), the 2025-07 rotation resync recorded
as open tickets only (1,601 closed tickets keep key-1 hashes), and contract 276 re-papered after its
scrub, then ended and deleted. CB-02 and CB-04 are relabelled forced. Warehouse ops after CB-04 are
renumbered +1 (CB-04 adds ops 0028). Details, validation and rejected options:
`HARDENING-V2.md`, "Hardening round after Sol screen 1". Rebase tool:
`sequences/cdcbridge/testing/harden_round2.py`.

Round 2b (2026-12-10, after static-leak round 2): CB-02's crux was passed by a read-only hedge
(`cancelled_at IS NULL` on a guessed column). Production now also has staff reinstatements of
self-service cancellations (`app.orders.reinstated_at`, `cancelled_at` kept) and re-cancellations,
and the shop's admin view `app.admin_orders_v`. `HARDENING-V2.md`, "Round 2b". Rebase tool:
`sequences/cdcbridge/testing/harden_round2b.py`.
