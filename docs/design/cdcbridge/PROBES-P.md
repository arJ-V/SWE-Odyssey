# cdcbridge: platform probes (P-list), 2026-12-06

PORTFOLIO-REVIEW-1 ruling 10 requires the P-list (SEQUENCE.md section 3) to be probed on a box
before the build is authorised; ruling 2 puts PGDATA in an image stage on the target image. Run on
**odyssey-build-4** (amd64; trial containers limited as `sequence.toml` says: main 4 CPU / 6 GB);
the arm64 half of P1 and P10 on an arm64 Docker host (Apple silicon, the 8 CPU local VM).

**Verdict: buildable, with five design changes (section 3).** P1, the deciding probe, holds: a
PGDATA snapshot made in the `production` stage on `postgres:16.6-bookworm` comes back with every
slot, `catalog_xmin`, the retained WAL and the pending backlog identical, on every restore, in
1.8 s, on both architectures. It needs the generator remedy the design anticipated (PG 16 loses a
slot position confirmed by feedback alone; reproduced). Fifteen of 21 facts hold as written; P1,
P7, P8 and P20 hold with a correction to the wording; P12 and P21 do not hold as written. Reset
2.0 s; grading of the probe ticket 3.8 s. One finding is platform-wide (section 3, change 5): a
grader cannot void a run.

## 1. What was built

`sequences/cdcbridge/probes/` (not the sequence):

| Piece | What |
|---|---|
| `stack/` | A compose probe sequence (`cdcbridge-probe`, placeholder ticket PC-01) run through the platform's controller with `devstack.py`. Services: `db` (the one `[platform].reset` service), main, odyssey-controller |
| `stack/environment/Dockerfile` | Stages `production` (`FROM ${PG_IMAGE}`), `truth-export` (`FROM scratch`), `db` (`FROM ${PG_IMAGE}`, copies the tarball and `production.meta` from `production`), `agent` (Temurin 21.0.5 jammy, Gradle 8.12.1 offline, PgJDBC 42.7.4 and duckdb_jdbc 1.1.3 jars, grader venv with duckdb 1.1.3) |
| `stack/environment/platform/production/` | `gen.sh`: initdb `--locale=C --encoding=UTF8 --wal-segsize=1`, `wal_level=logical`, the shop schema and about 60 MB of data at 4.1's row counts, publication `cdc_main` (insert, update; nine members; `customers` FULL, `products` NOTHING), slots `ledger_audit` (test_decoding), `cdcbridge_dr`, `cdcbridge_main`, a DR window, the 06:00 stop, `shop_template`, a 312-transaction backlog, `platform.production_meta`, the PG 16 slot test, clean shutdown, `tar --zstd`, `production.meta`, then the **in-stage restore check** (slot positions, `catalog_xmin`, peek digests of the backlog, the DR window and `ledger_audit`; the build fails on any difference) |
| `stack/environment/platform/db/cdc-start.sh` | Refuses to start unless `postgres --version`, `uname -m` and the glibc line equal `production.meta`; unpacks onto the tmpfs PGDATA; execs the entrypoint |
| `stack/environment/platform/java/` | `CdcProbe.java` (PgJDBC replication stream, DuckDB opens) and `kt_gen.py`: a synthetic Gradle/Kotlin project with the design's 15 modules and dependency graph, 960k characters of Kotlin plus 230k of tests (219 files), on kotlinx-serialization (compiler plugin), PgJDBC, duckdb_jdbc and Clikt, with strict dependency locking and the design's `gradle.properties`, warmed in the image then offline |
| `cdc_facts.py`, `cdc_jvm.sh`, `kt_times.sh` | The SQL facts (a pgoutput decoder), the JVM and DuckDB facts, and the Gradle and JVM timings |

## 2. Results per P-item

| ID | Result | Measured | Evidence and notes |
|---|---|---|---|
| P1 | **PASS with the generator remedy** | Snapshot: PGDATA 448 MB on tmpfs (two 142 MB databases, `shop` and `shop_template`, plus WAL), tarball **84 MB** (design: about 40 MB); unpack 0.41-0.42 s; restart to healthy 1.79-1.82 s | In-stage restore check passes on every build: `cdcbridge_main`, `cdcbridge_dr`, `ledger_audit` come back with identical `confirmed_flush_lsn`, `restart_lsn` and `catalog_xmin`, and identical peek digests of the backlog (705 messages), the DR window (3,105) and the audit slot. **PG 16.6 loses a feedback-only position, reproduced on both architectures:** a slot whose `confirmed_flush_lsn` moved by `pg_recvlogical` feedback while `restart_lsn` and `catalog_xmin` stayed put came back at its old position after the clean shutdown (`fb_none`: 0/16B987D8 before, 0/16B975B8 after). `pg_replication_slot_advance(slot, confirmed_flush_lsn)` (advance to the position it already has) fixed it (`fb_same` kept), and so did the client streaming again after a CHECKPOINT (`fb_restart`). Whether a streamed slot ends in the losing state depends on timing (a running-xacts record landing during the stream): the same script lost a position in one build and not in the next. So the generator must apply remedy (a) to every slot before shutdown, and the in-stage check is necessary, not belt and braces. **Ten resets through the controller** (`odyssey-reset`): 2.00-2.03 s each, slot and backlog digests identical every time. **Ten cold resets with the container removed** (`compose rm -sf db` then `up --wait db`): healthy in 1.82-1.85 s, `FailingStreak 0`, digests identical. **Two architectures:** the stage builds on amd64 and arm64; LSN-free truth (six table content digests, message counts) is identical once the generator is deterministic. Two generator bugs had made it differ (an `UPDATE ... updated_at = now()` and autovacuum, whose relcache invalidations make pgoutput re-send Relation messages at timing-dependent points); with `autovacuum = off` and explicit timestamps it matches. LSNs differ by architecture, as 2.5 says |
| P2 | **PASS** | In an UPDATE that does not touch an 8.3 KB TOASTed column, the new tuple carries it as `'u'` under DEFAULT, USING INDEX and FULL; under FULL the old tuple (`'O'`) carries the full 8,320-byte value | pgoutput decoded by the probe's own parser |
| P3 | **PASS** | UPDATE on a table with no primary key in a publication that publishes updates, and on one with REPLICA IDENTITY NOTHING: `55000 cannot update table "..." because it does not have a replica identity and publishes updates`; INSERT works | |
| P4 | **PASS** | Relation names decoded for a monthly-partitioned table with `publish_via_partition_root = false`: the leaves (`t_part_2026_10`, `t_part_2026_11`) | |
| P5 | **PASS** | `ADD COLUMN ... NOT NULL DEFAULT 30`: relfilenode unchanged (no rewrite), nothing decoded | |
| P6 | **PASS** | Dropping and adding columns decodes nothing; the next UPDATE is preceded by a Relation message with the new column list (`id, status, payment_terms_days, contact_phone`) | |
| P7 | **PASS** (one wording fix) | Peek keeps `confirmed_flush_lsn`; get moves it (0/16FEFC60 → 0/16FF0D88). A PgJDBC 42.7.4 stream of `cdcbridge_dr` that read all 3,105 messages for 4 s and never called `setFlushedLSN` left the slot at 0/E509D48 | PgJDBC does not report flush LSN 0 until set, as the design says: `getLastFlushedLSN()` returns the slot's start position (0/E509D48), and status updates send that, so the slot does not move. The fact the design uses holds |
| P8 | **PASS** (one wording fix) | `pg_replication_slot_advance` to an earlier LSN is **refused**: `55000 cannot advance replication slot to 0/16FEFC60, minimum is 0/16FF0D88` (not silently ignored). A stream requested from `restart_lsn` (before `confirmed_flush_lsn`) delivered its first message at 0/16B84DF0, the first pending change, and the slot did not move | |
| P9 | **PASS** | While one JVM holds `wh.duckdb` read-write, a second JVM's read-write and read-only opens and Python duckdb 1.1.3's read-only open all fail: `IO Error: Could not set lock on file ...: Conflicting lock is held in .../java (PID 500)` | |
| P10 | **PASS** (amd64 and arm64) | As `nobody` with `-Djava.io.tmpdir=<run home>/tmp`, duckdb_jdbc 1.1.3 loads its native library and opens a database (v1.1.3) on linux/amd64 and linux/arm64 | |
| P11 | **PASS** | The warm `GRADLE_USER_HOME` (473 MB) with the offline init script builds every module offline; a new dependency fails with `Could not resolve com.google.guava:guava:33.3.1-jre. > No cached version ... available for offline mode` | The trial's network was not cut for this run (`allow_internet = true` in the probe); offline mode is enforced by the init script, as the design has it |
| P12 | **FAIL as written** | `Probe.kt` replaced by different content of the same size (73 bytes) and the same mtime: with the project's `.gradle/` kept, Gradle did **not** recompile it, with a warm daemon and with a new daemon (the CLI still printed the old constant); with `.gradle/` removed it recompiled | Gradle trusts its per-project file-hash cache keyed on path, size and mtime. The design's premise (setup's tree rebuild removes `.gradle/`) makes the step boundary safe; inside a turn, a same-size same-mtime change is possible only by tools that preserve mtimes. Change 2 |
| P13 | **PASS** | 4 CPUs, main: first build after setup with one module edited (daemon start, configuration, base build cache) **74.8 s** (budget 90); incremental edit in `apply` with a warm daemon **22.8 s** (35); `:apply:test` **6.0 s** (60); full `test` **99.9 s** (240); an edit in `core` 66.8 s. Grader's trusted build as `cdcbuild` (no daemon, no configuration cache, seeded copy of the cache, `:app:installDist :cli:installDist`) **29.0 s**, 6.6 s on a second run (150); the seeded copy 0.4 s | amd64 only; arm64 was not timed (the local VM is shared). The synthetic tests are simple; the design's integration tests on scratch databases will take longer, and the 240 s budget has room |
| P14 | **PASS** | Bridge-style start (JVM, replication connection, streaming) 0.25 s compiled (0.6 s through the source launcher); first message 0.06 s later. CLI start 147 ms without and 72 ms with an AppCDS archive (averages of 20) | Budgets 3 s and 1.5 s |
| P15 | **PASS** | During the full test run plus the bridge-style stream and Postgres: main cgroup peak 2,392 MiB of 6,144; db 474-502 MiB | Two trials (about 6.6 GB each at the limits) fit the 15.6 GB local VM |
| P16 | **PASS** | `bash -l` as root and as `nobody` finds `/opt/java/openjdk/bin/java` and `/opt/gradle/gradle-8.12.1/bin/gradle` (`/etc/profile.d/10-jvm.sh` plus `/usr/local/bin` links) | |
| P17 | **PASS** | PgJDBC 42.7.4 opens a logical replication connection (`replication=database`, `preferQueryMode=simple`, `assumeMinServerVersion=16`) as `cdc_builder` through the snapshot's `pg_hba.conf` (`host replication cdc_builder samenet scram-sha-256`) in 0.15 s and streams | |
| P18 | **PASS** | A row inserted before `ALTER PUBLICATION ... ADD TABLE` is not decoded from a slot older than the add; the row inserted after it is | |
| P19 | **PASS** | `CREATE DATABASE shop_rh_x TEMPLATE shop_template STRATEGY FILE_COPY` as the builder: **0.06 s** for 142 MB; publications, publication members (9), replica identities (`customers=f, products=n`), partitions (68) and ACLs equal the template's | |
| P20 | **PASS** (one wording fix) | Peeking the `test_decoding` slot with pgoutput's options fails at once: `22023 option "proto_version" = "1" is unknown`, so a blanket "replay every other slot" fails loudly on `ledger_audit` | Read without options, its output is text (`BEGIN 2022`, `table public.t_late: INSERT: ...`). Its first byte is `B`, so a pgoutput parser that does not check message lengths would take it for a Begin; the base parser must check lengths |
| P21 | **FAIL as written** (premise) | `DROP DATABASE shop_rh_x` while an **inactive** logical slot exists in it **succeeds and drops the slot** with it (no error, the slot is gone). Only an **active** slot blocks it (`55006 database "shop_rh_act" is used by an active logical replication slot`); after the client stopped, the drop succeeded and took the slot | The rest holds: the source fact behind restore detection (the builder consumed `cdcbridge_main` to 0/1702B578; after `odyssey-reset` it was at its production position 0/E550E98, behind what a warehouse would have recorded); production's 3 slots + 3 rehearsal + 2 grader slots fit `max_replication_slots = 16`. Change 3 |

### 2.1 The agent reset, cold start, memory and grading

| Measure | Result |
|---|---|
| Reset service | `db` |
| Cold start (`devstack up`, images built) | 27 s with the `production` stage rebuilt; image build from nothing: agent 176 s (Gradle warm-up of the synthetic project included), `production` 17-24 s |
| Setup reset | 2.2 s |
| `odyssey-reset`, 10 consecutive | 2.00-2.03 s (restart to healthy 1.79-1.82 s, identity 0.2 s), wall 2.2-2.4 s |
| Container removed and recreated, 10 consecutive | 1.82-1.85 s to healthy |
| Readiness flakes | None (`FailingStreak 0` every time; slot and backlog digests identical in all 20 resets) |
| Memory | db 474-502 MiB (448 MB of it tmpfs); main 2.4 GB at peak during the full test run |
| Grade (`devstack grade PC-01`: grade-reset, verifier identity, the clean-start assertion) | **3.8 s**, reward 1; grade-reset 2.02 s |

**Grading time (ruling 8).** The design estimates 450-650 s per run (`verifier_timeout_sec = 1200`),
mostly two trusted builds at 100-150 s each. Measured: the trusted build of the base-size project
is 29 s from the seeded cache (edited modules add their compile time: 20-60 s for `apply` or
`core`), deploys and the bridge start are seconds, grade-reset 2 s. Two trusted builds, two deploys,
the backlog drain and 60-240 s of scenarios fit about 300 s; the 1,200 s timeout can drop to 600.

## 3. Proposed design changes (for the owner; not applied to SEQUENCE.md)

1. **Generator (P1).** Before the clean shutdown, call `pg_replication_slot_advance(slot,
   confirmed_flush_lsn)` for every slot the base bridge confirmed by feedback (remedy (a) in 2.5
   step 6; PG 16.6 needs it), keep the in-stage check, and add to 4.2: `autovacuum = off` and no
   `now()` in the generator (both made the backlog's decoded message count and the truth differ
   between builds). Correct the snapshot size to about 85 MB compressed and 450 MB on tmpfs at the
   described content.
2. **Stale classes (P12).** Keep the rule that the step's tree rebuild removes the project's
   `.gradle/` (it is what makes P12 safe), and add the design's fallback to graders anyway: the
   trusted build runs in a fresh `src/` whose files get the copy time as mtime (already in 2.4
   item 3), so graders never meet the stale case. State in 2.6 that within a turn Gradle trusts
   size and mtime.
3. **Rehearsal slots (P21).** On PG 16, dropping a clone drops its inactive slots with it and only
   an active slot blocks the drop. `cdcctl rehearse drop` can simply drop the clone (after stopping
   its bridge), and `rehearse gc` should look for clones (`shop_rh_*`) whose warehouse copy is gone,
   not for `rh_*` slots. The 2026-04 postmortem ("disk full from a forgotten rehearsal slot")
   stays true: a live clone's slot retains WAL. The clean-start assertion is unchanged.
4. **Wording (P7, P8, P20).** PgJDBC reports the start position as flushed until `setFlushedLSN`
   (not 0); `pg_replication_slot_advance` backwards is refused with 55000 (not silently ignored);
   the base pgoutput parser checks message lengths (test_decoding output starts with `B`).
5. **Void on a clean-start mismatch: a platform change (affects govdata too).** 2.3 says a
   clean-start mismatch gets "one retry of `grade-reset`, then the run is void, never passed or
   failed". The platform cannot do either today: the controller allows `grade-reset` **once per
   step** and only before `verifier-creds`, and a ticket's `run.sh` can only produce reward 0 or 1
   (`reward.json`'s `error` flag is set only by test.sh itself, on timeouts and platform faults).
   Proposed (scripts/atlas, not done here): an optional `[grading] clean_start = "<command>"` that
   test.sh runs as the verifier between `grade-reset` and `run.sh`; on failure test.sh asks for a
   second `grade-reset` (the controller allowing two per step), reruns the command, and on a second
   failure writes `error: 1` with reason "clean start failed". Without it, a mismatch would fail the
   agent for an infrastructure fault. Twenty restores here never produced a mismatch, so it is rare;
   the mechanism is still needed before tickets rely on the assertion.

Also, as in 9 (ruling 8): `verifier_timeout_sec` 1200 → 600, target about 300 s.

With changes 1-4 (design text) and 5 (a small platform change), the P-list gives no reason to
hold the build: **cdcbridge's build can be authorised**. No crux, request or label changes.

## 4. Reproducing

```
docker buildx build --target truth-export --output type=local,dest=/tmp/cdc-truth sequences/cdcbridge/probes/stack/environment   # P1 stage, per arch
devstack.py --name cdc-probe up sequences/cdcbridge/probes/stack
devstack.py --name cdc-probe state sequences/cdcbridge/probes/stack PC-01
devstack.py --name cdc-probe agent-reset sequences/cdcbridge/probes/stack --repeat 10
docker exec cdc-probe-main-1 bash -c 'set -a; . /shared/agent/credentials.env; set +a; /opt/atlas-grader/bin/python3 /probes/cdc_facts.py; bash /probes/cdc_jvm.sh'
docker exec cdc-probe-main-1 bash /probes/kt_times.sh
devstack.py --name cdc-probe state ... PC-01 --gold --discard && devstack.py --name cdc-probe grade ... PC-01
```
