# streamyard: platform probes (P-list), 2026-12-06

PORTFOLIO-REVIEW-1 ruling 10 requires the P-list (SEQUENCE.md section 4) to be probed on a box
before the build is authorised. Run on **odyssey-build-4** (32 CPU, 61 GB; every trial container
limited as `sequence.toml` says: main 4 CPU / 3.5 GB, redpanda 1.5 GB, db 1.2 GB).

**Verdict: buildable, with five design changes (section 3).** Twelve of the seventeen facts hold as
written, P1 holds once one cluster setting is added, P15 holds at the design's described content but
not at its stated dump size, and three facts (P8b, P12, P13) do not hold as written; each has a
fallback the design already names or a small change proposed below. Resets are 6 s (budget 45 s);
grading of the probe ticket is 8.4 s including a 6.0 s grade-reset.

## 1. What was built

`sequences/streamyard/probes/` (not the sequence; nothing of it is a ticket):

| Piece | What |
|---|---|
| `stack/` | A compose probe sequence (`streamyard-probe`, one placeholder ticket PX-01) so every reset runs through the platform's own controller: `devstack.py up/state/agent-reset/grade`. Services as SEQUENCE.md 2.1: `redpanda` (target `sy-redpanda`) and `db` (target `sy-db`) are the `[platform].reset` services, main, odyssey-controller |
| `stack/environment/platform/seed/` | `syp` (Go 1.26.10, franz-go v1.22.4 / kadm v1.20.1 / kmsg v1.15.3, hamba/avro v2.31.0, pgx v5.13.0, klauspost/compress v1.20.5): `gen` writes the production bundle in an image stage, `apply` is the seeder `start.sh` runs, `digest`, `sandbox`, and `probe p4..p13` |
| `stack/environment/platform/redpanda/` | `start.sh` (PID 1 under Docker's init: wipe, render config, start, seed, verify, ready), `redpanda.yaml`, `bootstrap.yaml`, `issue.sh` (SCRAM users and ACLs as the per-start superuser) |
| `stack/environment/platform/pgdata/`, `initdb/` | The Postgres history generated in an image stage (`pg_dump -Fc` of schema `sy`), restored at every `db` start into template `streamyard_production`, then `streamyard` by `FILE_COPY` |
| `stack/environment/platform/credentials` | The hook: Redpanda users through `docker exec ... /opt/sy/issue.sh` (the superuser password never leaves the container), Postgres passwords |
| `p14_gen.py`, `p14.sh` | P14: a synthetic Go module at the base size, timed as `nobody` and as `sygrader` |

Pins used: `redpandadata/redpanda:v25.3.18@sha256:f932b4eb...` (2026-10-23), `postgres:17.12-alpine@sha256:f9cf3e1f...`,
`golang:1.26.10-bookworm@sha256:5de7c99e...`, grader venv `confluent-kafka==2.6.1`, `fastavro==1.9.7`,
`psycopg[binary]==3.2.3`, `httpx==0.27.2`, `pytest==8.4.1`. `rpk` in main is the image's
`/opt/redpanda/libexec/rpk` (the `/usr/bin/rpk` and `/opt/redpanda/bin/rpk` in the image are shell wrappers).

Production at the design's sizes (2.3): 679,052 records, 209 MB of keys and values, 9 topics and
41 partitions (`orders.v2` 6p 290k, `orders.json` 41k, `refunds.v1` 18k, `payments.v1` 260k,
`shipments.v1` 8p 61k, `inventory.state` 12p compacted with tombstones, three DLQ topics with
envelope headers), 14 subjects / 46 schema ids with one soft delete and per-subject FULL and
BACKWARD levels, 12 groups (74 group partitions, two of them stalled behind the high watermark).
Bundle 69.5 MB zstd. Postgres: 250k orders, 750k lines, 260k payments, 18,146 refunds and the
other design tables; dump 40.8 MB (`-Fc`), database 258 MB.

## 2. Results per P-item

| ID | Result | Measured | Evidence and notes |
|---|---|---|---|
| P1 | **PASS with a change** | Redpanda ready 0.43 s after start on tmpfs (1 GiB), uid 101, container limit 1.5 GB | Redpanda runs on tmpfs (it logs "tmpfs ... unsupported configuration" as an ERROR line and runs). **But** `storage_min_free_bytes` defaults to 5 GiB, more than the tmpfs: about 60 s after start the broker logs `rejecting produce request: no disk space; bytes free less than configurable threshold` and refuses every produce, and `rpk cluster health` reports `Healthy: false, [high_disk_usage_nodes]`. The seeding (4 s) gets in before it, so the failure shows only at the agent's or grader's first produce. With `storage_min_free_bytes: 33554432` in `.bootstrap.yaml` produce works after 70 s and later. Change 1. The writable-layer fallback is not needed |
| P2 | **PASS** | Full reset through the controller 5.9-6.1 s (budget 45 s): restart to healthy 5.6-5.8 s, identity 0.25 s | Inside it: Redpanda ready 0.43 s, seeding 679k records 4.0-4.7 s (read 0.4, topics 1.8, registry 0.5, records 0.8, groups 0.4, verify 0.1); Postgres restore in parallel (P15). P2b (data-directory copy) is not needed |
| P3 | **PASS** | Two resets: identical high watermarks (41 partitions), group offsets (74), registry (versions, ids, configs) and a sha256 over every seeded record's (partition, offset, timestamp, key, value, headers) | `records_sha256 601a39aa...` also identical after the images were rebuilt (same generator, same bundle), and in the grade run after grade-reset |
| P4 | **PASS** | `ListOffsetsAfterMilli(2026-11-01)` on `orders.v2` p0 = 24,869: record 24,868 at 2026-10-31T23:58:28Z, record 24,869 at 2026-11-01T00:00:33Z | Timestamp type CreateTime; a record dated 2026-10-05 produced on 2026-12-06 to a `retention.ms=-1` topic comes back with its CreateTime. No skew setting was needed |
| P5 | **PASS** | Raw `OffsetCommit` (generation -1, empty member) to a new group: no error; `FetchOffsets` returns 100/101/102 with metadata `seeded-by-p5`; a franz-go group member joining later starts at 100/101/102 | Expiry: on a scratch broker with `group_offset_retention_sec=20` (check every 2 s) an empty group's offsets are gone (group Dead) within 45 s; with `null` they are still there after 45 s. Seeded offsets in the stack held for the whole session. The 6 h window itself was not waited out; the mechanism that would expire them is shown off |
| P6 | **PASS** | Seeding registers 46 versions into an empty built-in registry and gets ids 1..46 in registration order (the seeder fails on any other id; it never did in 14 starts); the next registration gets 47 | Per-subject compatibility survives the bundle's own later steps (FULL, BACKWARD, and "not configured" read back as set). `GET /schemas/ids/{id}/versions` returns the subject and version (`[{"subject":"marketing.campaigns-value","version":3}]` for id 41). `mode=IMPORT` is not needed |
| P7 | **PASS** | Under FULL: adding `PARTNER_COURIER` to an enum without a default is refused (409 `MISSING_ENUM_SYMBOLS ... [PARTNER_COURIER]`); adding a default `WEB` is accepted; then adding the symbol is accepted | Exactly H1e's two-version rule |
| P8 | **PASS** (through schema resolution) | `avro.NewSchemaCompatibility().Resolve(reader, writer)` fails once per writer schema: `reader Channel is missing symbol PARTNER_COURIER`; with the symbol added to the reader, resolution and decode succeed | So "every record of that writer schema fails, naming the symbol" holds when `codec.Reader` resolves per writer id, as it must. Decoding the writer's bytes with the reader schema directly (no resolution) fails per record with `unknown enum symbol` and **does not name the symbol**: the base must resolve, never decode raw with the reader schema |
| P8b | **FAIL as written** | hamba/avro v2.31.0 `Unmarshal`: a record cut **inside a string's bytes** gives `ID: unexpected EOF`; cut **inside the string's varint length prefix** gives **no error**; cut **at a field boundary** (enum missing) gives **no error**; trailing bytes after a complete record give no error | Fallback as the design says (the generator truncates only inside a string's bytes), plus change 2: `codec.Reader`'s trailing-byte check must be a round-trip length check (re-encode the decoded value with the writer schema and compare lengths), which catches both the trailing case (verified) and short reads that hamba accepts |
| P9 | **PASS** (by an accelerated control) | see 2.1 | |
| P10 | **PASS** with one note | Builder: create, alter config, produce to, and delete topics; commit and delete groups; register a schema; set a subject's compatibility; soft-delete a subject: all succeed. Create a user (`AlterUserSCRAMs`), create an ACL, alter broker config: `CLUSTER_AUTHORIZATION_FAILED`. Registry `PUT /mode IMPORT`: `403 superuser role required`. The admin API (127.0.0.1:9644 in the redpanda container) is unreachable from main | The verifier, made a superuser by the hook, adds a DENY WRITE on a topic for `User:builder`: the builder's next produce fails at once (`TOPIC_AUTHORIZATION_FAILED`, 0 ms, the same client, no cached authorization), so SX-05's DLQ-before-commit check works. **Note:** the builder can also change the registry's **global** compatibility (`PUT /config` → NONE: 200) and delete other teams' subjects. Redpanda's Schema Registry authorization (per-subject ACLs) is an Enterprise feature, so this cannot be narrowed on the community build; grade-reset undoes it, so grading is safe. Change 3 records it |
| P11 | **PASS** | Under a heavier-than-grader load (a full sandbox copy of 679k records, six concurrent full-topic consumers, a Go build of the synthetic module and a 250k-row `CREATE TABLE AS`, 16 s): cgroup peaks redpanda 1242 / 1536 MiB, db 966 / 1228 MiB, main 2994 / 3584 MiB; no OOM | About 5.2 GB per trial at peak, so two trials fit the 15.6 GB local VM. Headroom shrinks with every sandbox: see P15 and change 4 |
| P12 | **FAIL as written** | The rebalance harness does not give "autocommit duplicates every time, runner none". With 4 partitions and a 400-record in-flight batch, three runs each: franz-go autocommit of polled offsets: 0 duplicates; `AutoCommitMarks` with marks after the handler: 0; a runner with `BlockRebalanceOnPoll`, commit after the handler and commit of marked offsets on revoke: **200 duplicates every run** (A wrote 400, B re-read the 200 records of the two partitions that moved, although A's commits all returned no error) | With one partition, the default cooperative-sticky balancer leaves the partition with A and nothing is re-delivered. With more, which partitions move is the balancer's choice and only records of moved partitions can be duplicated. So whether a design duplicates depends on the balancer, the batch and a commit that Redpanda acknowledged and the joining member did not see. Change 5: use the design's fallback (SIGKILL while blocked, the crash path, plus the replay tool) for SX-02/07/08, and add a base-build probe of the house runner itself |
| P13 | **FAIL as written** | The builder's `DeleteTopics` works. A franz-go group consumer subscribed to both topics keeps consuming the other topic (the record produced after the delete arrived) and `PollFetches` surfaces **no error**; the only trace is four INFO log lines `metadata update triggered; why: re-updating due to inner errors: UNKNOWN_TOPIC_OR_PARTITION{p13-a-...}` | So "the consumer retries without progress on its other topics" is not what the client does. Change 5: SX-04's check judges what the runner is designed to do with a vanished topic (the design's fallback: treat it as fatal and exit, or keep going and log), not a stall the library does not produce |
| P14 | **PASS** | Synthetic module, 285 files, 875k characters of Go plus 200k of tests, 12 core packages imported by 13 internal ones and 10 commands, on franz-go, pgx and hamba/avro, in main (4 CPUs): no build cache (module cache warm) 14.2 s; first build of a fresh tree with the seeded image cache 6.8 s; incremental leaf edit 0.9 s, core edit 1.5 s; `go test ./...` 3.3 s; trusted `streamctl` as `sygrader` from a seeded cache 12.9 s (budget 30), then every command 1.4 s | Budgets are 90 / 15 / 60 / 30 s. The trusted build missed the seeded cache because it builds with `-trimpath` and the image warmed without it: warm the grader cache with the same flags. The synthetic tests are trivial; real `kfake` tests will be slower, and the 60 s budget has room |
| P15 | **PASS at the design's described content, FAIL at its stated size** | Described content (250k orders, lines, payments, refunds and the other tables) gives a **40.8 MB** dump, not 110 MB: `pg_restore -j 4` 1.5 s, template copy (`FILE_COPY`) 0.14 s, ready 2.7 s from container start, cgroup peak 890 MiB of 1228 (the template and the live copy are both on tmpfs: 783 MB) | A 126 MB dump (403 MB database) restores in 2.3 s with 4 GB but is **OOM-killed at the design's 1.2 GB limit on every start** (peak 1302 MiB). One `sy_sbx_<n>` clone (`FILE_COPY`, 0.12 s) lifts the db to 1055 MiB; a **second sandbox clone OOM-kills the db** at 1.2 GB. Change 4 |
| P16 | **PASS** | Copy of every production topic (9) and group (12) to `sbx1.*`: 679,052 records, 2.6 s wall (create 1.8 s, copy 0.8 s); records (with offsets), high watermarks and group offsets identical to production's | Redpanda tmpfs 231 MB to 347 MB with one sandbox |

### 2.1 P9 (segments and compaction)

Six hours were not waited out in a trial-shaped stack (every reset restarts the broker). Instead,
a scratch broker of the same version ran two compacted topics side by side with
`log_compaction_interval_ms=10000`, 300 records over 50 keys each and `segment.bytes` 1 GiB:

| Time | `segment.ms` = 10 min (the cluster's `log_segment_ms_min`) | `segment.ms` = 30 days (the design) |
|---|---|---|
| t+2 min | 300 records, 1 segment | 300 records, 1 segment |
| t+6 min | 300 records, 1 segment | 300 records, 1 segment |
| t+11 min | **50 records, 2 segments** (rolled at 10 min, then compacted to the latest per key) | 300 records, 1 segment |
| t+14, t+18 min | 50 records, 2 segments | 300 records, 1 segment |

So segments roll only on `segment.ms` / `segment.bytes`, compaction touches only closed segments,
and the design's 30-day, 1 GiB settings keep `inventory.state` exactly as seeded for any trial.
In the stack, every seeded partition has one segment (`0-1-v1.log`, 13.8 MB preallocated, on tmpfs).
The grader-side fallback (latest-per-key expectations) costs nothing and is still advisable.

### 2.2 The agent reset, cold start, memory and grading

| Measure | Result |
|---|---|
| Reset services | `redpanda`, `db` (both restarted in parallel by `restore_production`) |
| Cold start (containers removed, images built, `devstack up` to all healthy) | 10.9 s, three times (10.85-10.87 s). From nothing (every image stage built, base images pulled): 52 s |
| Setup reset (setup.sh through the controller) | 5.2-6.3 s |
| `odyssey-reset`, 10 consecutive (`devstack.py agent-reset --repeat 10 --deploy`) | 6.02-6.07 s each (restart to healthy 5.72-5.76 s, identity 0.24-0.26 s), wall 6.2-6.4 s; then `deploy --all` 0.2 s |
| Readiness flakes | None: every reset healthy on the first check after restart; `FailingStreak 0`, `RestartCount 0`; 14 Redpanda starts seeded and verified (manifest high watermarks, group offsets, a three-partition sample digest) |
| Memory | redpanda 544 MiB settled, 793 MiB with one sandbox, 1242 MiB peak under load; db 797-962 MiB; main 1.2 GB under load (cgroup peak 3.0 GB with builds) |
| Grade (`devstack grade PX-01`: grade-reset, verifier identity, run.sh, regression bookkeeping) | **8.4 s** in all, reward 1; grade-reset 6.03 s; the clean-start check (every record of production hashed, 41 high watermarks, 74 group offsets, 14 subjects, Postgres count) 0.6 s |

**Grading time (ruling 8).** The design budgets `verifier_timeout_sec = 1500` with checks of
200-600 s "catch-ups over about 3k-30k records". The measured throughput says otherwise: a Go
consumer reads all 679k production records in 0.6 s, the full sandbox copy takes 2.6 s, the
grade-reset 6 s and the trusted build 13 s. Catch-ups of 30k records by consumers that write
Postgres are seconds, not minutes, if graders wait on high-watermark deadlines (as 11 item 6 says)
rather than sleeps. Change 5 proposes a grading budget of about 300 s per ticket, which fits ruling 8.

## 3. Proposed design changes (for the owner; not applied to SEQUENCE.md)

1. **Redpanda's free-space floor (P1).** Add `storage_min_free_bytes: 33554432` to the rendered
   `.bootstrap.yaml` (2.3 step 2), and make `redpanda`'s healthcheck "`/run/sy/ready` exists and the
   admin API `/v1/status/ready` answers" instead of `rpk cluster health`, which reports unhealthy
   on any disk alert. Keep the tmpfs data directory; owner decision 2's writable-layer fallback is
   not needed.
2. **Truncated records (P8b).** `codec.Reader` checks a decode by re-encoding with the writer
   schema and comparing lengths (hamba/avro returns no error for a cut inside a varint length
   prefix or at a field boundary, and ignores trailing bytes); the generator cuts SX-05's corrupt
   records inside a string's bytes, where hamba itself reports `unexpected EOF`. P8 holds only
   through `SchemaCompatibility.Resolve` per writer id; the base never decodes raw with the reader
   schema.
3. **Registry powers (P10).** Record in 2.2 that the builder can also set the global compatibility
   and delete any subject (no Schema Registry ACLs on the community build). Graders already trust
   nothing in the registry after grade-reset; no check changes.
4. **Postgres size and memory (P15, P11).** Keep the dump at the content 2.3 describes (about 40 MB,
   258 MB database), and write "about 40 MB" in 2.3 and P15. Either raise `db` to 1.6 GB, or have
   `streamctl sandbox create` keep at most one live Postgres sandbox (refusing a second and naming
   the live one), because each `FILE_COPY` clone adds the database's full size to tmpfs, which the
   container's memory limit counts: at 1.2 GB the second clone OOM-kills `db`. The same holds for
   Redpanda's 1.5 GB (each Kafka sandbox adds about 116 MB of tmpfs). Recommended: 1.6 GB for db
   and at most two sandboxes; per trial about 6.6 GB, still two trials on the local VM.
5. **Consumer harnesses and grading (P12, P13, ruling 8).**
   - SX-02, SX-07, SX-08 use the named fallback: graders SIGKILL the consumer while its handler is
     blocked on the locked table (the crash path) and use `streamctl replay`, not a second member
     joining. Add a phase-1 probe of the base's `consume.Run` itself, under a cooperative rebalance
     on Redpanda (the probe's runner-shaped consumer re-delivered 200 records every run while its
     commits reported success); the house runner must pass it before SX-02's reference is written.
   - SX-04's vanished-topic check judges the runner's documented policy, not a stall: franz-go
     keeps consuming the other topics and reports the deleted one only in its log.
   - `verifier_timeout_sec` 1500 → 600, with a target of about 300 s per ticket (grade-reset 6 s,
     trusted build 13 s, previous release and upgrade, catch-ups on high-watermark deadlines).
     Section 13's 200-600 s for checks has no measured basis.

With these, the P-list gives no reason to hold the build: **streamyard's build can be authorised**
once the owner accepts changes 1-5 (none touches a crux, a ticket's request or a forced label).

## 4. Reproducing

```
devstack.py --name sy-probe up sequences/streamyard/probes/stack
devstack.py --name sy-probe state sequences/streamyard/probes/stack PX-01
devstack.py --name sy-probe agent-reset sequences/streamyard/probes/stack --repeat 10 --deploy
docker exec sy-probe-main-1 bash -c 'set -a; . /shared/agent/credentials.env; set +a; /opt/sy-tools/bin/syp probe p4'   # p5 p7 p8 p13
devstack.py --name sy-probe sh --verifier sequences/streamyard/probes/stack -- bash -c '...syp probe p10'          # see the log
devstack.py --name sy-probe state ... PX-01 --gold --discard && devstack.py --name sy-probe grade ... PX-01
```
