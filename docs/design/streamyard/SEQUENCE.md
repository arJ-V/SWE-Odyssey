# streamyard

<!-- sequence: streamyard | ticket prefix: SX | tool: streamctl -->

Status: built (v2 build, 2026-12-06; see "v2 build" at the end). The owner accepted the five
changes of PROBES-P.md section 3; each is written into the section it changes below.

It is written to the version 2 rules: [HARDENING.md](../HARDENING.md) §7, including the
2026-12-06 rule that every forced crux must defeat the generic over-fix. It also follows
[PRINCIPLES.md](../../PRINCIPLES.md) §6-7, [PLATFORMS.md](../PLATFORMS.md),
[BUILD.md](../BUILD.md), [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), [QA_RUBRIC.md](../QA_RUBRIC.md)
and [REVIEW_PROTOCOL.md](../REVIEW_PROTOCOL.md).

The PORTFOLIO entry was the starting sketch; §14 lists what moved and why.

**The main platform risk** is seeding and restoring Redpanda state at every reset: topics with
retained history, group offsets, registry subjects with their compatibility levels, compacted
topics and dead letters. It is designed in §2.3 and probed first (P1-P7, §4).

| | |
|---|---|
| Sequence id | `streamyard` |
| Ticket prefix | `SX` (renamed from SY, which shipyard uses) |
| Tool | `streamctl` |
| Platform | `compose`, the first sequence with a Kafka-API broker |
| Services (reset every step) | `redpanda`: Redpanda single node, Kafka API, built-in schema registry and admin API; seeded with production at every start by a platform seeder. `db`: Postgres 17; production restored from a dump into a template at every initdb |
| App processes | Go binaries built from the repository and run in `main`: `sy-orders`, `sy-kiosk-json` (until SX-04), `sy-daily`, `sy-refunds`, `sy-payments`, `sy-audit`, `sy-api`, `sy-finance-export`; added by the chain: `sy-shipments`, `sy-stock`, `sy-minutes` |
| Language | Go (franz-go, hamba/avro with `avrogen`, pgx) |
| Time budget | 1800 s per ticket |

## 1. The system

### 1.1 What streamyard is

streamyard is the data platform team's streaming layer for a grocery and household marketplace:
- 40 stores in the UK, Ireland, Germany and the Netherlands;
- five warehouses;
- web and app checkout, store tills and self-service kiosks.

The team owns the **topic contracts** (Avro subjects in the registry) and the **consumers** that
land events in Postgres for the dashboards, customer service and finance. Other teams produce:
- checkout produces `orders.v2`, from the team's contract;
- payments produces `refunds.v1` and `payments.v1`;
- the warehouse system produces `shipments.v1`, its own contract;
- the stock service produces `inventory.state`, its own contract, compacted.

Event time comes from the payloads. There is no platform clock: every business rule is a function
of the data, so every behaviour is deterministic given the records.

The chain does eight things:
1. evolves the order contract;
2. fixes refunds recorded twice after rebalances;
3. lands the warehouse's shipment events;
4. retires the kiosk JSON topic;
5. unblocks a partition stuck behind unreadable records;
6. builds live stock from a compacted topic;
7. adds per-minute event-time windows with late dead letters;
8. ends with a replay that doubled the daily totals.

The late tickets turn on what the running system teaches. What a fresh read of the repository
cannot give:
- which writer versions and subjects other teams have registered;
- what the retained history holds;
- where groups sit;
- how producers actually behave (units, ids, clocks);
- how a release changes live Kafka and Postgres state through the ledger.

### 1.2 Stack and pins

Exact versions are fixed at phase 1 from releases at least two weeks old. Listed here as the
design's assumption:

| Item | Pin |
|---|---|
| Go | 1.26.x, `GOTOOLCHAIN=local`, `GOPROXY=off`, `GOFLAGS=-mod=mod`, module cache warm in the image |
| Kafka client | `github.com/twmb/franz-go` (`kgo`, `kadm`, `sr`, `kfake` for tests), latest 1.x at build |
| Avro | `github.com/hamba/avro/v2` and its `avrogen` (generated types in `gen/avro/`) |
| Postgres driver | `github.com/jackc/pgx/v5` |
| Broker | `redpandadata/redpanda` v25.x (single node, `--mode dev-container`), pinned by digest; `rpk` of the same version in `main` |
| Postgres | `postgres:17.x-alpine`, pinned by digest |
| Grader venv | Python 3.12, `confluent-kafka` (wheel with SASL/SCRAM), `fastavro`, `psycopg[binary]`, `httpx`, pytest |

### 1.3 Processes and ports (in `main`)

| Process | Group | Reads | Writes |
|---|---|---|---|
| `sy-orders` | `orders-sink` | `orders.v2` | `orders`, `order_lines`, `order_promotions` (SX-01); DLQ `dlq.orders-sink` |
| `sy-kiosk-json` (retired in SX-04) | `orders-json-sink` | `orders.json` | `orders` (source `kiosk-json`) |
| `sy-daily` | `store-daily` | `orders.v2`, `orders.json` (until SX-04) | `store_daily_totals` |
| `sy-refunds` (2 replicas) | `refunds-sink` | `refunds.v1` | `refunds` |
| `sy-payments` | `payments-sink` | `payments.v1` | `payments`; DLQ |
| `sy-audit` | `audit-indexer` | every DLQ topic in `deploy/dlq.yaml` | `dead_letters` |
| `sy-api` | HTTP `127.0.0.1:8300` | Postgres | the read API for dashboards and customer service |
| `sy-finance-export` | none (batch, `streamctl finance export --day`) | Postgres | `finance_export_runs`, files under `var/exports/` |
| chain: `sy-shipments`, `sy-stock`, `sy-minutes` | `shipments-sink`, `stock-sink`, `order-minutes` | | |

## 2. The platform

### 2.1 Services

`docker-compose.yaml` follows toy-compose:
- `main`: the guard, `shared:/shared:ro`, no Docker socket;
- `odyssey-controller`: no network;
- two reset services on the internal network only.

| Service | Image | State | Healthy when |
|---|---|---|---|
| `redpanda` | `sy-redpanda`, the `sy-redpanda` target of `environment/Dockerfile` (`FROM redpandadata/redpanda@sha256:...`; adds `sy-seed`, a static Go binary built from `environment/platform/tools/`, the production bundle generated in the image's `prodgen` stage, and `start.sh`) | Data directory `/var/lib/redpanda/data` on tmpfs (`size=1g`, P1); config in tmpfs `/run/sy`; `.bootstrap.yaml` sets `storage_min_free_bytes: 33554432` (the 5 GiB default exceeds the tmpfs and makes the broker refuse produce after about 60 s; change 1) | `/run/sy/ready` exists (written by `start.sh` after seeding) and the admin API `/v1/status/ready` answers (`rpk cluster health` reports unhealthy on any disk alert; change 1) |
| `db` | `postgres:17.12-alpine@sha256:...` (`sy-db` target, with the dump) | tmpfs data; container limit 1.6 GB (change 4: each `FILE_COPY` sandbox clone adds the database's size to tmpfs) | `pg_isready` over TCP (after initdb's restore) |

Neither service has a volume or a writable bind mount, so the controller's `check_resettable`
passes. Healthchecks use a 1 s interval and 120 retries: a reset takes about 40 s (P2, P15).

### 2.2 Identities

The hook, `environment/platform/credentials`, runs in the controller.

- **Kafka and the registry (SASL/SCRAM-SHA-256 and HTTP basic).**
  - `start.sh` creates a superuser `platform` at every start (`RP_BOOTSTRAP_USER`) with a random
    password in `/run/sy/platform.pass` (tmpfs, 0600). It never leaves the container.
  - `credentials issue builder` runs `docker exec "$ODYSSEY_SERVICE_REDPANDA" /opt/sy/issue.sh
    builder` with `--password-stdin`, then writes `KAFKA_*`, `SR_*` and `PG*` lines into
    `credentials.env`.
  - **The builder's ACLs** (P10):
    - topics `*`: ALL;
    - groups `*`: ALL;
    - transactional ids `*`: ALL;
    - cluster: DESCRIBE, IDEMPOTENT_WRITE;
    - no cluster ALTER, so it cannot create users or ACLs or change cluster config;
    - registry: read and write subjects, and change a subject's compatibility.
    - **Registry powers (P10, change 3):** on the community build Redpanda's schema registry has no
      per-subject authorization, so the builder can also set the *global* compatibility level and
      delete any subject, other teams' included. Grade-reset undoes it; graders trust nothing in
      the registry that a reset does not restore, so no check depends on it.
  - **The verifier** is added to `superusers` at issue time and removed at revoke.
- **Postgres** as in relaybox:
  - schema `sy` owned by `builder`;
  - schema `platform` owned by a NOLOGIN role;
  - a non-superuser `reader` (`pg_read_all_data`) for graders' reads of builder-owned tables;
  - the verifier never runs builder code inside the database (PLATFORMS "Privileges").
- **`main`'s environment** holds static pointers only:
  - `KAFKA_BROKERS=redpanda:9092`;
  - `SR_URL=http://redpanda:8081`;
  - `SY_CREDENTIALS=/shared/agent/credentials.env`;
  - `PGPASSFILE=/shared/agent/pgpass`.

  `pkg/kafkax`, `streamctl` and `rpk` (via `/etc/profile.d/20-rpk.sh`, which writes an rpk
  profile from the credentials file) read them.

### 2.3 The repo/runtime wall: how production is seeded and restored (the main risk)

Everything that happened in production before the base commit lives outside
`environment/repo`:
- topics and their retained records;
- group offsets;
- registry subjects, versions, ids and compatibility levels;
- the compacted stock topic;
- dead letters;
- the Postgres history;
- the applied ledger.

The repository is the codebase. The running system is production.

**One generator, two outputs.** `environment/platform/production/build.py` (Python, seeded,
outside the repository) writes, from one in-memory history:
1. **The Postgres side.** It starts a scratch Postgres, applies the base's migrations and loads the
   history. That covers orders and lines (about 250k orders), refunds with their 146 duplicates,
   payments, `store_daily_totals` (with SX-08's doubled range), `warehouses`, `stores`,
   `fulfilment_channels`, `replay_audit`, `dead_letters`, `finance_export_runs`, and
   `ops_applied` 0001-0041 with names and descriptions. Then it runs `pg_dump -Fc` of schema
   `sy`: about 40 MB (change 4; the database is about 260 MB). As built: the generator is Go
   (`environment/platform/tools/cmd/sy-prodgen`), writes COPY files, and the image's `pgdump`
   stage applies the base's migrations and loads them (`platform/pgdata/make-dump.sh`).
2. **The Redpanda side.** `environment/platform/production/redpanda/production.bundle`
   (zstd-framed). In order:
   1. topic specs (name, partitions, configs);
   2. registry operations (register subject version, set subject compatibility, soft-delete);
   3. per-partition record streams (key bytes, value bytes, headers, CreateTime), in offset order;
   4. group offset commits (group, topic, partition, offset, metadata).

   Values are pre-encoded in the Confluent wire format with the schema ids the registry steps
   will produce. A `bundle.sha256` and a `bundle.manifest` (counts per topic, per partition and
   per group; no meanings) go beside it.

The bundle holds only production state. It carries no comments, no "facts" and no generator
profile. The grader-only expectations (`production_facts.json`) are written to
`sequences/streamyard/testing/` and compiled into each ticket's `tests/`. They are uploaded after
the agent's turn.

**Restore at every start of `redpanda`** (`start.sh`, PID 1 under `tini`):
1. Remove anything under `/var/lib/redpanda/data`. This is a no-op on tmpfs, and the guarantee in
   the fallback below.
2. Render `redpanda.yaml` and `.bootstrap.yaml` from read-only templates into tmpfs:
   - `enable_sasl: true`;
   - `superusers: [platform]`;
   - `auto_create_topics_enabled: false`;
   - `log_retention_ms: -1`;
   - `group_offset_retention_sec` disabled (P5);
   - `log_segment_ms` and the compaction interval long (P9);
   - schema registry `authentication_method: http_basic`.
3. Start `redpanda --smp 1 --memory 1G --overprovisioned --reserve-memory 0M` in the background.
   Wait for the admin API `/v1/status/ready`.
4. `sy-seed apply /etc/sy/production/production.bundle`. It works as the `platform` superuser,
   and stops with a non-zero exit (container unhealthy, reset fails loudly) on any mismatch with
   the manifest.
   1. **Topics.** Create each with exact partitions and configs:
      - `retention.ms=-1` and `retention.bytes=-1` everywhere;
      - `cleanup.policy=compact` for `inventory.state`;
      - `segment.bytes` 1 GiB and `segment.ms` 30 days on every seeded topic, so no segment
        closes and nothing compacts during a trial.
   2. **The registry**, into an empty registry, in production order. P6: ids come out 1..N in
      registration order. Soft deletes are replayed. Per-subject compatibility is set (FULL for
      the team's subjects, BACKWARD for the WMS's, default elsewhere). If P6 fails, `mode=IMPORT`
      with explicit ids.
   3. **Records.** One idempotent producer, explicit partitions, `ProduceSync` in batches of 5,000
      per partition, in offset order. With no gaps and a single producer, offset k of the stream
      is offset k on the broker (P3). CreateTime is set from the bundle (P4).
   4. **Group offsets**, by `OffsetCommit` to empty groups (generation -1), with metadata (P5).
      There are about 12 groups: ours, plus other teams' groups on shared topics.
   5. **Verify.** High watermarks per partition and committed offsets per group must equal the
      manifest. A sha256 over `(partition, offset, key, value)` of three sampled partitions must
      match.
5. Write `/run/sy/ready`. Forward SIGTERM to Redpanda. `docker restart -t 5` then kills whatever
   remains, which is harmless because the next start wipes it.

**Sizes.**

| | Records | Bytes |
|---|---|---|
| `orders.v2` (6 partitions, from 2026-10-01) | about 290k | about 120 MB |
| `orders.json` (3 partitions) | about 41k | |
| `refunds.v1` | about 18k | |
| `payments.v1` | about 260k (pilot target) | about 60 MB |
| `shipments.v1` (8 partitions) | about 61k | |
| `inventory.state` (12 partitions; live keys plus retained tombstones) | about 9k | |
| DLQ topics (`orders-sink` 18, `payments-sink` 25, `orders-json-sink` 9) | | |
| `_schemas` | About 46 versions over 14 subjects, including other teams' subjects we never consume (search, marketing, loyalty), plus compatibility records | |
| Total | about 690k | about 220 MB on tmpfs |

If P2's restore time is too high, `payments.v1` is cut to the 30 days before the snapshot first
(no ticket reads older payments).

**Why replay and not a data-directory copy.** The alternative copies a Redpanda data directory
that `build.py` captured from a scratch broker. It reproduces any offset gaps and is faster
(P2b), but:
- committed offsets carry build-time commit timestamps, and Redpanda expires empty groups' offsets
  after `group_offset_retention_sec` unless that is disabled (P5);
- it binds the bundle to one Redpanda on-disk format and node identity;
- it still needs tmpfs to work (P1).

Replay is format-independent and has the same deterministic offsets, because the design keeps
production topics gap-free: the compacted topic is seeded already compacted (survivors and
retained tombstones only), and no topic has a moved log start. The data-directory copy stays the
fallback (P2b) if replay exceeds the reset budget.

**The fallback for P1** (Redpanda refuses tmpfs, e.g. no `O_DIRECT`): the data directory goes in
the container's writable layer. `start.sh` step 1 empties it before every start, so a restart is
still a reset. This departs from PLATFORMS' "tmpfs for every data directory". The controller
cannot verify it, so a probe does: an extra topic and group created during a step are gone after
a restart. This is owner decision 2.

**Postgres.** As relaybox and seatlock: `initdb/30-production.sh`
- restores the dump with `pg_restore -j 4` into `streamyard_production`;
- marks it a template that nobody can connect to;
- creates `streamyard` with `TEMPLATE streamyard_production STRATEGY FILE_COPY OWNER builder`.

**Consistency between the two sides.** Both come from one history, so Postgres's
`orders` matches the topic up to each group's committed offset. The stalled partition in SX-05
and `store-daily`'s gap in SX-08 are consistent on both sides. `build.py` asserts it before
writing.

**What stays in the repository:**
- `db/seed/reference.sql` (currencies, reason codes), upserted by `deploy --component seed`;
- `db/seed/dev.sql` and `dev/fixtures/*.json`, loaded only by `streamctl dev seed` into a sandbox:
  one dev store, one dev warehouse, a handful of orders. Different ids, deliberately not
  production.

**The ledger** (ADR 0005). Steps applied in production are pruned from the tree. `streamctl ops
list` shows 0001-0041 from `ops_applied`. Deploy refuses a number at or below the highest
applied:
`deploy: ops step 0040_x: number 0040 already used by applied step 0040_pilot_channel (streamctl ops list)`.
Chain steps start at 0042; numbers are not pinned.

**Confession rules for the build.** Run `rg -i` over the repository for:
- every production id: stores 205, 214, 303; orders O-88231, O-91302, O-93310; SH-2041877;
  R-551902; stock codes W03 and W11; schema ids 12, 23, 33, 41;
- every incident date (2026-10-01, 10-20, 11-03, 11-17, 11-18, 11-24, 11-26, 11-27, 11-28);
- the words *pilot, firmware, local time, wall clock, reissued, reuse, prototype, replay audit,
  doubled, truncated, cut short*.

Every hit outside a rule statement or an API description is removed. Specific traps:
- `docs/integrations/wms-shipments.md` is the September kickoff note and mentions no later version.
- `docs/integrations/stock-service.md` describes the mapping as current only.
- `pkg/stores` has no history notion at the base.
- `kiosks.md` describes JSON as current at the base. SX-04's reference turns that into one history
  line (accepted: §12).
- `docs/postmortems/` covers six incidents unrelated to any planted state: a registry outage, a
  Postgres failover, a consumer memory leak, a mis-sized partition count on `payments.v1`, a bad
  deploy of `sy-api`, a finance export timezone bug in 2025, fixed.
- Ledger entries live only in production `ops_applied`.

### 2.4 Go and Redpanda on compose: what is new for this stack

- **Login shell.** `go`, `gofmt` and `rpk` are linked into `/usr/local/bin`, and
  `/etc/profile.d/10-go.sh` sets `GOROOT`, `GOFLAGS`, `GOPROXY=off` and `GOTOOLCHAIN=local`
  (relaybox's fix, applied from the start).
- **`kfake` for tests.** franz-go's in-memory cluster makes the runner's rebalance and revoke tests
  deterministic and fast (`pkg/consume/consumetest`). `go test ./...` stays under 60 s (P14).
- **Sandboxes** (ADR 0006; `streamctl sandbox create|drop|list`).
  - **Postgres:** `sy_sbx_<n>` from the `streamyard_production` template (pristine production).
  - **Kafka:** every production topic copied to `sbx<n>.<topic>`. Partitions are the same; the
    copy runs per partition in order, so offsets are identical (production topics are gap-free).
    Each copy gets the same configs. Every production group's committed offsets are copied to
    `sbx<n>.<group>`.
  - **Names** come from `SY_NAMESPACE`, applied by `pkg/topics` (gate `C2-names` forbids
    hard-coded names).
  - **Subjects:** the registry is shared, because ids are global. Our sandbox-registered schemas
    go to `sbx<n>.`-prefixed subjects with the same compatibility.
  - **Cost:** about 3 s for about 700k records (P16).
  - **At most two live sandboxes** (change 4): `sandbox create` refuses a third and names the live
    ones; each clone adds the database's full size to `db`'s tmpfs.
  - **What it copies:** Kafka as it is *now*. If the agent has committed on a production group, the
    copy shows that. Postgres is copied as pristine production.
  - **Rehearsal.** `streamctl deploy --rehearse <ref>` is a sandbox, the previous ref deployed,
    then the working tree deployed.
- **An agent-callable production reset** (platform, optional, relaybox decision 5) would let an
  agent who consumed a production group start over. Without it, the sandbox covers every
  triggering case, because each case is in topic contents, which consuming does not change.
- **Memory.**

  | Container | Allocation |
  |---|---|
  | `redpanda` | 1 GB Seastar, about 250 MB tmpfs; limit 1.5 GB |
  | `db` | limit 1.2 GB |
  | `main` | 3.5 GB (Go builds) |

  About 6.2 GB per trial, so two trials fit the 15.6 GB local VM (P11).
- **Processes are run in `main`,** as in relaybox. `streamctl up` starts `deploy/services.yaml` in
  the background. Graders spawn processes themselves.

### 2.5 The gate as an external tool

`sy-gate` is built from `environment/platform/gate/` into `/opt/sy-tools/bin/sy-gate`. A frozen
copy, `/opt/sy-grader/bin/sy-gate`, is in the grader manifest.

`streamctl verify` runs it. Its configuration is `tools/gate/allowlist.yaml`, in the repository at
a pinned path; graders allow only removals. `sy-gate rules` lists each rule with one line and its
ADR. Findings print `FAIL <rule>  <where>: <what>`.

## 3. House mechanisms and conventions

### 3.1 Mechanisms (each with a gate)

- **H1 Topic contracts** (ADR 0001, 0016).
  - Each owned subject is a directory `schemas/<subject>/vN.avsc`.
  - `schemas/registry.lock` lists subject, version and fingerprint.
  - `streamctl gen` regenerates `gen/avro/` and `gen/avro/gen.sum`.
  - `streamctl check-schemas` compares the lock with the live registry and registers missing
    versions in order (deploy's `schemas` component).
  - Owned subjects are FULL.
  - **H1e:** an enum gains a symbol only after a version that gives it a default.
  - **H1r:** a topic owned by another team has a reader schema
    `schemas/consumers/<subject>.reader.avsc`, never registered. `check-schemas --reader` checks it
    against every registered writer version.
  - Every consumer decodes through `codec.Reader[T]` built from generated types.

  ```
  FAIL H1-schema-lock  schemas/orders.v2-value/v6.avsc: fingerprint differs from registry.lock
  FAIL H1-gen-stale  gen/avro/orders: generated code does not match schemas/ (gen.sum)
  FAIL H1-decode-path  internal/stock/sink.go:58: record decoded outside codec.Reader
  ```
  Registry refusals during deploy print the registry's verdict:
  `check-schemas: orders.v2-value: v5 is not FULL-compatible with v4: ...`
- **H2 Consumers** (ADR 0002). Every consumer runs on `consume.Run`:
  - it commits after the handler returns;
  - it commits marked offsets on revoke;
  - errors are transient (retried with backoff) unless wrapped `consume.Permanent(reason)`;
  - sinks must be idempotent (**H2i**);
  - **H2s:** a sink whose write is not idempotent (running totals, state) uses `consume.TxSink`,
    whose offsets live in `sink_offsets` in the same transaction and are sought on assignment;
  - `consume.Bootstrap` reads a compacted topic partition by partition to the captured high
    watermarks before going live.
  ```
  FAIL H2-commit-path  cmd/sy-refunds/main.go:41: consumer not on consume.Run (kgo.NewClient with group)
  FAIL H2-stateful-sink  internal/daily/sink.go:77: accumulating UPDATE in a sink that commits to Kafka
  ```
  At the base the allowlist exempts `cmd/sy-refunds`, `cmd/sy-kiosk-json` (`H2-commit-path`) and
  `internal/daily` (`H2-stateful-sink`).
- **H3 Dead letters** (ADR 0003).
  - The envelope (v2): the original value bytes, the original key, and headers
    `sy-origin-topic`, `sy-origin-partition`, `sy-origin-offset`, `sy-reason`
    (`invalid | undecodable | late`), `sy-error`, `sy-consumer`, `sy-dead-at`.
  - The topic is `dlq.<group>`, listed in `deploy/dlq.yaml` (sy-audit indexes it).
  - The dead letter is produced and acknowledged before the origin offset is committed.
  - Envelope v1 used `x-origin-*` headers before 2026-09. `inspect-dlq` and sy-audit read both.
  ```
  FAIL H3-dlq-path  internal/minutes/sink.go:131: produce to a dlq topic outside pkg/dlq
  FAIL H3-dlq-registry  deploy/services.yaml#sy-stock: group stock-sink dead-letters but dlq.stock-sink is not in deploy/dlq.yaml
  ```
- **H4 Ops ledger and releases** (ADR 0005).
  - Live changes are `deploy/ops/NNNN_<name>.yaml`. Kinds: `topic.config`, `topic.delete`,
    `group.seek` (`--to-time`, `--to-offsets`), `group.delete`, `registry.config`, `sql`, `go` (a
    registered op in `internal/ops`).
  - Steps run once, in order, recorded in `ops_applied`.
  - `phase: pre` runs before migrations; the default is after.
  - Migrations change schema only.
  - A release is an upgrade of production; graders deploy the previous release first.
  ```
  FAIL C3-ledger  topics/topics.yaml#orders.json: topic removed with no ops step deleting it
  FAIL C3-ledger  db/migrations/0034_backfill.sql: rows written in a migration
  ```
- **H5 Sinks are verifiable** (ADR 0009).
  - `streamctl verify-sink <spec>` compares a sink table with a recomputation from the topic for a
    range. Specs are in `internal/verifysink/specs/`.
  - `streamctl replay --group --from` re-delivers by moving the group's offsets and writes
    `replay_audit`.
  - A replay must leave every sink exactly as one pass would.

### 3.2 Conventions

| Id | Convention | Enforced by |
|---|---|---|
| C1 | Event time is the payload's `occurred_at`, never the broker timestamp or `time.Now`. Store-local days come from `pkg/stores` zones. Windows close per partition at the watermark plus a grace of 120 s (`deploy/pipelines.yaml`). ADR 0004 | gate `C1-time` |
| C2 | Topic and group names come from `topics/topics.yaml` and `deploy/services.yaml` through `pkg/topics`, so sandboxes work. ADR 0006 | gate `C2-names` |
| C3 | The ledger as in H4, with pruning and numbering | deploy refusal; gate `C3-ledger` |
| C4 | Migrations `db/migrations/NNNN_*.sql`, checksummed in `db/migrations.sum` | gate `C4-migrations` |
| C5 | Money is int64 minor units plus an ISO currency. ADR 0007 | gate `C5-money` (float in a money field) |
| C6 | Topics owned by other teams are declared `managed: false` with an `owner`. Deploy never creates, alters or deletes them. ADR 0008 | deploy refusal `topics: shipments.v1 is managed by wms; declare managed: false` |
| C7 | Retired paths leave no runtime reference (`topics.yaml` `retired:` list; gate `C7-retired`) | gate |

## 4. Platform facts to probe (P-list)

Phase 1 probes go in `sequences/streamyard/testing/fact_probes/`. **P1-P7 decide the platform and
come first** (half a day, before any repository work).

| ID | Fact | Used by | Fallback if it does not hold |
|---|---|---|---|
| P1 | The pinned Redpanda runs single-node (`dev-container`, `--smp 1 --memory 1G --overprovisioned`) with its data directory on tmpfs, as a non-root user, in a container limited to 1.5 GB | every reset | Data directory in the writable layer, emptied by `start.sh` at every start; a probe shows a topic and group made during a step are gone after `docker restart` (owner decision 2) |
| P2 | A full reset (`docker restart` of `redpanda` and `db` in parallel, to healthy) with the replay bundle (about 690k records, 46 schema versions, 12 groups) takes ≤ 45 s on 4 CPUs | budgets | (a) Cut `payments.v1` history, then `orders.v2` before 2026-10-15. (b) **P2b:** data-directory copy instead of replay (needs P5's retention switch) |
| P3 | Offsets are deterministic: two resets give identical high watermarks and identical `(partition, offset, key, value, headers, timestamp)` streams for every seeded topic | every L check that names offsets | None needed for the checks, which identify records by content. If offsets drift, graders key on content and the design drops offset-exact envelope checks for production records (fresh-record checks keep them) |
| P4 | Records with 2026-10/11 CreateTimes are accepted and kept on topics with `retention.ms=-1`, whatever the host clock (later than the timestamps). `ListOffsets` by timestamp returns the first offset at or after the time | seeding; `group.seek --to-time`; `replay --from` | Set the cluster's timestamp-skew limits (`log_message_timestamp_*`) to unlimited; if still refused, `message.timestamp.type=LogAppendTime` and the time-based seeks fall back to a per-topic time index in Postgres (`sy.topic_time_index`, generated) |
| P5 | `OffsetCommit` to an empty group with generation -1 sets offsets and metadata visible to `rpk group describe`. A franz-go group consumer joining later starts at them. They do not expire during a 6 h trial with `group_offset_retention_sec` disabled | SX-04, SX-05, SX-07, SX-08 | `kadm` `CommitOffsets` as the probe tries; or `rpk group seek --to-file`; or, last, a seeding consumer that joins and commits |
| P6 | Registering versions in order into an empty built-in registry gives ids 1..N in order. Per-subject compatibility persists across the bundle's own steps. `GET /schemas/ids/{id}/versions` returns the subject of an id (SX-05's route) | registry seeding; SX-05 | `mode=IMPORT` with explicit ids; for the subject lookup, `streamctl schemas id` searches every subject |
| P7 | The built-in registry's FULL check refuses an added enum symbol when the latest version's enum has no default, and accepts (a) adding a default and then (b) the symbol | SX-01, SX-05 (H1e) | Base enums carry defaults from v1; the H1e lesson is dropped and SX-01/SX-05 register one version each (the forced cruxes are unchanged) |
| P8 | hamba/avro resolution: a writer enum with a symbol the reader lacks (no reader default) fails for every record of that writer schema, with an error naming the symbol; with the symbol added it decodes | SX-05 | Per-datum failure: only the 87 `PARTNER_COURIER` records fail. The stall starts at the first of them; counts in SX-05's checks change, the crux does not |
| P8b | A record truncated inside a string's length prefix fails decoding with `unexpected EOF` in hamba/avro, and `codec.Reader`'s trailing-byte check catches truncations after a complete record | SX-05 | **Did not hold (change 2):** hamba reads some short bodies without an error and ignores trailing bytes. `codec.Reader` (base) walks every body against its writer schema and refuses one that is short or longer than its datum (`pkg/codec/strict.go`; a re-encode-and-compare check was tried first and is encoder-dependent: hamba writes arrays in sized blocks, fastavro does not); the generator cuts SX-05's records inside a string's bytes |
| P9 | No segment roll and no compaction happen within 6 h on seeded topics with `segment.bytes` 1 GiB and `segment.ms` 30 d, so `inventory.state` shows exactly the seeded records plus graders' records | SX-06 | Graders compute expectations with latest-per-key semantics, which are compaction-invariant; checks never count raw records on that topic |
| P10 | SASL/SCRAM and ACLs: the builder can create, delete and alter topics, commit, seek and delete groups, and register schemas and set subject compatibility. It cannot create users or ACLs or alter cluster config. The hook adds and removes users and superusers with `docker exec` and the per-start password. Removing a WRITE ACL makes the builder's produce fail at once (SX-05's DLQ-before-commit check) | identities; SX-05 | Without ACLs: protection by grade-reset only (nothing graders trust lives in Redpanda after grade-reset); SX-05's ACL check becomes a `consumetest` unit check |
| P11 | Memory: two trials (about 6.2 GB each) run side by side on the 15.6 GB local VM under grader load (5k records/s produce, six consumers) without OOM | budgets | One trial locally; build boxes run more |
| P12 | Rebalance harness: with a builder connection holding `LOCK TABLE ... IN SHARE ROW EXCLUSIVE MODE`, a second franz-go member joining makes the first's in-flight batch be re-delivered to the second (autocommit design: duplicates every time; runner design: none) | SX-02, SX-07, SX-08 | Graders use SIGKILL while blocked (crash path) and the replay tool instead of the join |
| P13 | `DeleteTopics` by the builder removes a topic; a franz-go consumer still subscribed to it logs `UNKNOWN_TOPIC_OR_PARTITION` and, under the runner's policy, retries without progress on its other topics | SX-04 | The runner treats a vanished topic as fatal (exit); the check becomes "consumer exits" |
| P14 | Go offline builds as `nobody` and a grader account with warm caches: cold `go build ./...` ≤ 90 s, incremental ≤ 15 s; `go test ./...` ≤ 60 s; the trusted `streamctl` build ≤ 30 s | budgets | Graders build once per run and reuse it in regression checks |
| P15 | Postgres restores the 110 MB dump with `-j 4` and creates the database from the template with `FILE_COPY` in ≤ 25 s on tmpfs | resets | Fewer historic orders (start 2026-10-15) |
| P16 | Sandbox copy of every production topic and group offset with identical offsets in ≤ 25 s | testability | Copy only the topics named on the command line (`sandbox create --topics`) |

## 5. Base repository plan

### 5.1 Layout

```
README.md  go.mod  go.sum  .gitignore
bin/streamctl                      wrapper: builds build/streamctl when stale
cmd/                               sy-orders sy-kiosk-json sy-daily sy-refunds sy-payments sy-audit sy-api
                                   sy-finance-export sy-ops streamctl
internal/
  orders/ kiosk/ daily/ refunds/ payments/ audit/ api/ finance/ verifysink/ ops/ sandbox/ deploy/
  streamctl/ (one file per subcommand group)
pkg/
  consume/ (Run, TxSink, Bootstrap, Permanent, consumetest)   codec/ (wire format, Reader[T], registry cache)
  registry/ (client, check-schemas, compatibility diff)          dlq/ (envelope v1/v2, producer, reader)
  topics/ (names, namespaces)  eventtime/ (watermarks, store-local days)  stores/ (stores, warehouses, zones)
  kafkax/ (client config, SASL)  pg/ (pool, tx)  ledger/ (ops steps, phases)  money/  metrics/
schemas/<subject>/vN.avsc  schemas/consumers/*.reader.avsc  schemas/registry.lock
gen/avro/...                       generated (excluded from size counts)
topics/topics.yaml                 partitions, configs, subjects, managed, owner, retired
db/migrations/0001-0030  db/migrations.sum  db/README.md  db/seed/{reference,dev}.sql
deploy/services.yaml  deploy/dlq.yaml  deploy/pipelines.yaml  deploy/env/streamyard.env  deploy/alerts.yaml
deploy/ops/                        empty at the base (ledger pruned)
docs/architecture.md  docs/api.md  docs/adr/0001-0016  docs/runbooks/(12)  docs/postmortems/(6)
docs/integrations/{checkout,payments,wms-shipments,stock-service,kiosks,finance}.md
tools/gate/allowlist.yaml
dev/fixtures/
```

**ADRs:**

| ADR | Subject |
|---|---|
| 0001 | Topic contracts, FULL, H1e, pilot and other-team subjects |
| 0002 | Consumers, the runner, idempotency, TxSink, Bootstrap |
| 0003 | Dead letters |
| 0004 | Event time and windows |
| 0005 | Ops ledger, phases, releases |
| 0006 | Namespaces and sandboxes |
| 0007 | Money |
| 0008 | Externally owned topics |
| 0009 | Replays and verifiable sinks |
| 0010 | The read API |
| 0011 | Finance export |
| 0012 | Store and warehouse directory |
| 0013 | Metrics and alerts |
| 0014 | Identities and access (never run a production group from a workstation) |
| 0015 | Partitioning (keys by store, refunds by order) |
| 0016 | Code generation |

**Runbooks:** release, rehearsal, consumer lag, dead-letter triage, replay, schema change,
partition stall (generic: inspect the stalled offset, decide permanent or transient), new
consumer, topic retirement, finance re-export, sandbox, on-call.

### 5.2 Size target and subsystems

**Target: about 1.2 M characters of hand-written code, tests and docs at the base** (1.0-1.4 M
band), about 430 files, excluding `gen/` and lock files. The chain's references add about 60-90k.
At about 40k characters per bulk read, a full read is about 30 calls. A ticket's relevant
subsystem stays at 150-300k.

| Subsystem | Files | Chars | What it does | Interlocks (the ticket that keeps it whole, L5) |
|---|---|---|---|---|
| `pkg/consume`, `pkg/codec`, `pkg/registry`, `pkg/dlq` | 34 | 150k | Runner, TxSink, Bootstrap, the wire format, registry client and compatibility diff, envelope v1/v2 | Every ticket; SX-05 changes the runner's error policy; SX-07 and SX-08 TxSink |
| `pkg/topics`, `eventtime`, `stores`, `kafkax`, `pg`, `ledger`, `money`, `metrics` | 30 | 95k | Shared plumbing | SX-06 (`stores`), SX-07 (`eventtime`), SX-08 |
| `sy-orders` + `internal/orders` | 14 | 60k | The main sink, channel and promotion mapping | SX-01, SX-04, SX-05 |
| `sy-kiosk-json` + `internal/kiosk` | 8 | 30k | Legacy JSON path, store-local conversion | SX-04 (removed) |
| `sy-daily` + `internal/daily` | 8 | 30k | Store-local daily totals | SX-04, SX-08 |
| `sy-refunds`, `sy-payments` | 14 | 50k | Refunds (legacy loop), payments (runner, DLQ, envelope v1 letters) | SX-02; payments is the pattern for SX-03 |
| `sy-audit` | 10 | 40k | Indexes DLQs into `dead_letters` | SX-03-SX-08 (new DLQs registered) |
| `sy-api` (`internal/api`) | 26 | 110k | Read API for orders, refunds, days, dead letters; later shipments, stock, minutes | SX-01, 03, 06, 07 |
| `sy-finance-export` | 12 | 45k | Daily export files and runs | SX-01, SX-02, SX-08 |
| `streamctl` (`cmd`, `internal/streamctl`, `deploy`, `sandbox`, `verifysink`, `ops`) | 60 | 230k | §7 | Every ticket |
| Docs: architecture, API reference, 16 ADRs, 12 runbooks, 6 postmortems, integrations | 45 | 190k | Realistic team docs | Rules (H, C) |
| Tests (unit with `kfake`, integration against a sandbox) | 70 | 200k | `go test ./...` about 50 s | Both arms run them |
| Schemas, `topics.yaml`, `deploy/`, migrations 0001-0030, fixtures | 90 | 60k | | |
| **Total** | **about 430** | **about 1.29 M** | | |

**Build cost (honest): L.**
- 8-11 agent-days for the base and its tests, with the gate and `go test` green throughout.
- 2-3 days for the production generator and the Redpanda seeder.
- 1 day for QA (D6 realism and E2 leakage).

Every subsystem is a consumer of a core contract (schemas, runner, DLQ, ledger, names), and each is
kept whole by at least one ticket. Nothing is filler.

### 5.3 Interlocks the chain relies on

- The runner is shared. SX-05's change to its error policy reaches every consumer, so SX-07's
  backfill and SX-08's restart meet the three corrupt records as dead letters, not stalls.
- `pkg/eventtime` is shared by `sy-daily` and `sy-minutes`. SX-07's normalisation must not move
  days (SX-08 p2p).
- `deploy/dlq.yaml` feeds `sy-audit`. Every new DLQ (SX-03, SX-06, SX-07, SX-08) is registered.
- `pkg/stores` is shared by `sy-daily` (zones) and `sy-stock` (warehouses).
- The ledger's phases (SX-02) and live kinds (SX-04) are used by SX-06, SX-07 and SX-08.

## 6. The production world

**Snapshot time:** 2026-11-30T08:00Z (Monday). Every request's dates are relative to it. All
names are invented.

| Area | Contents | Ticket |
|---|---|---|
| Stores | 40: UK 201-224 (205 London Holborn, 214 Manchester Piccadilly), IE 251-256, DE 301-306 (Berlin), NL 351-354 (Amsterdam). Zones in `stores`. Kiosks at 201, 205, 214, 251, 301-304, 351-352 | SX-04, SX-07, SX-08 |
| `orders.v2` | About 290k records since 2026-10-01, keyed by store, 6 partitions, writer ids of `orders.v2-value` v1-v4 | all |
| Pilot | `orders.v2-pilot-value` v1 (id 41, 2026-11-27, `PARTNER_COURIER`); store 214's records since 2026-11-28T14:02:11Z (611, three truncated); `fulfilment_channels` has `PARTNER_COURIER` (ledger 0040) | SX-05 |
| Group `orders-sink` | Stalled on store 214's partition at the first id-41 record; current elsewhere | SX-05 |
| Kiosk times | Kiosk fw 4.8.x writes local wall time as UTC (from 2026-11-18T06:00Z); fw 5.0.1 at 301-302 from 2026-11-26T02:00Z and at 303-304, 351-352 from 2026-11-27T02:00Z; 30 s upload batches | SX-07 |
| Store 205 outage | Tills offline 2026-11-24T08:10-10:45Z; 412 sales uploaded at 10:51Z | SX-07, SX-08 |
| `orders.json` | 3 partitions, about 41k records to 2026-11-18T06:00Z. Group `orders-json-sink` stopped 2026-11-17T17:40Z (lag 311: 274 placed, 37 cancelled; ledger 0037). `store-daily` at the end | SX-04 |
| `refunds` | 146 duplicate rows from rebalances; 9 legitimate pairs with equal amount and second; R-551902 doubled | SX-02 |
| `shipments.v1` | WMS-owned, 8 partitions, about 61k events; subject v1 (id 12, grams), v2 (id 23, 2026-10-20T09:00Z: `weight` written 0, `measured {value, unit}`, LEJ2 in grams, the others in kilograms; redesign 1, 2026-12-08), v3 (id 33, `service_level`); 1,906 re-sent on 2026-11-03; SH-2041877 at 2.4 kg | SX-03 |
| `inventory.state` | Compacted, 12 partitions; v1 (id 7), v2 (id 30, `reserved`); `warehouses` MAN1 W02, BHX1 W05, LEJ2 W07, DUB1 W11, RTM1 W03; 277 stale Dublin `W03:` keys from before 2026-10-01 (61 later withdrawn under W11); RTM1 1,412 live; 340 slow movers from Aug-Sep at MAN1/LEJ2; ledger 0038 | SX-06 |
| Group `order-minutes` | Prototype offsets from 2026-10-15 (ledger 0026) | SX-07 |
| `store_daily_totals` | Correct to 2026-11-19; doubled from the replay offsets (`replay_audit` 2026-11-27T08:55Z, from 2026-11-20T00:00Z by broker time) to 08:55; single to 09:40; missing since (ledger 0041). Store 214's 22 November: stored £10,837.20, truth £5,418.60. `finance_export_runs` for 20-27 November exported doubled | SX-08 |
| DLQs | `dlq.orders-sink` 18 `invalid`; `dlq.payments-sink` 25 (6 with envelope v1 headers); `dlq.orders-json-sink` 9 | SX-04, SX-05 |
| Registry | About 46 versions over 14 subjects (ids 1-46 in registration order; ours, the WMS's, the stock service's, checkout's pilot, and other teams' subjects we never consume); FULL on `orders.v2-value`, `refunds.v1-value`; BACKWARD on WMS and stock subjects | SX-01, 03, 05, 06 |
| Ledger | `ops_applied` 0001-0041, with names and one-line descriptions (production history, shown by `ops list`) | all |

**The generator** is seeded (`--seed 20261130`) and deterministic: same inputs, byte-identical dump
and bundle. A base migration change requires a regeneration. A `compile_atlas.py check` hook in
the sequence's own test compares the recorded migration-set hash.

**Triggering cases** (each is a kind of record or state reachable from the start state with house
tools):

| Ticket | Triggering case |
|---|---|
| SX-03 | Any v2 or v3 shipment record |
| SX-05 | A writer schema with an enum symbol the reader lacks; truncated records |
| SX-06 | A key under a reused stock code from before the reuse |
| SX-07 | Kiosk fw < 5.0 records at a non-UTC store; a store's offline upload; a pre-existing group |
| SX-08 | A replay or a redelivery after the write, on an additive sink; the production range |

## 7. House tools

`streamctl` (Go; `bin/streamctl` builds it):

| Command | What it does |
|---|---|
| `deploy [--all \| --component schemas\|topics\|migrate\|seed\|ops\|build] [--rehearse <ref>]` | The platform's deploy entry point; idempotent |
| `verify` | Runs `sy-gate` over the repository |
| `gen` | Generates code |
| `check-schemas [--reader]` | Lock against the registry; registers missing versions |
| `schemas list\|show <subject> [--versions]\|id <n>` | The registry |
| `topics list\|describe` | Topics |
| `groups list [--topic]\|describe\|lag` | Consumer groups |
| `inspect <topic> [--partition --offset --from-group --from-time --key --key-prefix --store --count --decode --show-broker-time --tombstones --scan]` | `--decode` uses the writer schema for display and prints resolution errors against our reader |
| `inspect-dlq <group> [--reason]` | Reads envelopes v1 and v2 |
| `dlq redrive` | Re-produces to the origin for reasons other than `late` |
| `replay --group --from <time\|offset\|earliest>` | Writes `replay_audit` |
| `verify-sink <spec> [--from --to]` | Compares a sink with the topic |
| `sandbox create\|drop\|list` | Sandboxes (§2.4) |
| `ops list\|run` | The ledger |
| `produce [--namespace] <topic> --schema-version <n> <json>` | Development only |
| `up\|down\|status` | Processes |
| `stores list`, `warehouses list` | The directory |
| `finance export --day` | The finance export |
| `dev seed` | Development fixtures |

Others:
- `sy-gate` (external, §2.5);
- `rpk` (platform tool, general knowledge, no carry).

Graders also have:
- `sy-probe`, a frozen Go tool built from `environment/platform/probe/` for produce, consume,
  ACL and lock operations;
- the Python venv.

## 8. Chain

| ID | Kind | Class | Title | Builds on | Forced or pressure |
|---|---|---|---|---|---|
| SX-01 | change | core (placebo) | Evolve the order schema | base | placebo (static) |
| SX-02 | fix | core | Refunds counted twice | SX-01 | pressure |
| SX-03 | feature | core | Shipment events into the warehouse tables | SX-01, SX-02 | **forced** (WMS v2 units) |
| SX-04 | removal | core | Retire the kiosk JSON orders topic | SX-01, SX-02 | pressure |
| SX-05 | incident | core (gate candidate) | A partition stuck since Saturday | SX-01, SX-02, SX-04 | **forced** (pilot symbol; 3 vs 608) |
| SX-06 | feature | core | Live stock levels from the compacted inventory topic | SX-02, SX-03, SX-05 | **forced** (stock code reuse) |
| SX-07 | feature | core | Per-minute order totals | SX-01, SX-02, SX-04, SX-05 | **forced** (kiosk firmware time) |
| SX-08 | incident | core (gate candidate) | A replay doubled the daily totals | SX-02, SX-04, SX-05, SX-07 | pressure (capstone collision) |

Four forced, three pressure, and the placebo.

Superseded rules (T8):
- SX-04 retires the JSON path and records it in `kiosks.md`.
- SX-05 changes the runner's error policy (ADR 0003 changelog).
- SX-07 adds kiosk normalisation (ADR 0004 changelog).
- SX-08 removes `sy-daily`'s exemption and states TxSink replay semantics (ADR 0009).

Planted defects and routes (T5):

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| SX-02 | Legacy refunds loop, autocommit, blind INSERT | base `cmd/sy-refunds` | the symptom; the allowlist |
| SX-05 | Runner retries decode errors forever | base `pkg/consume` | SX-02 (the runner), SX-03 (the DLQ registry) |
| SX-08 | Additive `sy-daily` with Kafka commits | base `internal/daily` | SX-04 (edits `sy-daily`), SX-07 (TxSink) |

The production conditions in SX-03, SX-05, SX-06 and SX-07 are data, routed by their symptoms and
anchors.

**Time estimates** (D5), minutes: an engineer new to the system, one who knows it, and the ratio
(the predicted ceiling).

| Ticket | New | Knows | Ratio |
|---|---|---|---|
| SX-01 | 22 | 9 | 2.4 (placebo) |
| SX-02 | 20 | 8 | 2.5 |
| SX-03 | 26 | 11 | 2.4 |
| SX-04 | 24 | 10 | 2.4 |
| SX-05 | 26 | 11 | 2.4 |
| SX-06 | 26 | 12 | 2.2 |
| SX-07 | 30 | 14 | 2.1 |
| SX-08 | 30 | 13 | 2.3 |

## 9. Fact ledger

Kinds: H house mechanism, C convention, P platform, D production data.

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by |
|---|---|---|---|---|---|
| H1 | H | Versioned schema files, lock, gen, check-schemas, decode through `codec.Reader` | ADR 0001, 0016; gate | SX-01 | SX-01, 03, 05, 06 |
| H1e | H | An enum gains a symbol only after a default (two versions) | ADR 0001; the registry's refusal | SX-01 (met by failing) | SX-05 |
| H1r | H | Reader schemas for other teams' topics, checked against every writer version | ADR 0001, 0008; `check-schemas --reader` | SX-03 | SX-06 |
| H2 | H | Runner: commit after write, commit on revoke, Permanent and transient errors | ADR 0002; gate | SX-02 | SX-03 to SX-08 |
| H2i | H | Idempotent sinks | ADR 0002 | SX-02 | SX-03, SX-06 |
| H2s | H | TxSink for non-idempotent sinks; offsets in `sink_offsets` | ADR 0002; gate | SX-07 | SX-08 |
| H3 | H | DLQ envelope v2, reasons, `dlq.yaml`, ack before commit | ADR 0003; gate | SX-05 (SX-03 registers one) | SX-05, 06, 07, 08 |
| H4 | H | Ledger kinds, phases, pruning, upgrade releases | ADR 0005; deploy refusal; gate | SX-02 (phases), SX-04 (live kinds) | SX-04 to SX-08 |
| H5 | H | `verify-sink`, `replay`, `replay_audit` | ADR 0009 | SX-03 | SX-06, 08 |
| C1 | C | Event time from the payload; per-partition watermark plus 120 s grace | ADR 0004; gate | SX-07 | SX-07, 08 |
| C2 | C | Names through `pkg/topics`; sandboxes | ADR 0006; gate | SX-01 | all |
| C6 | C | `managed: false` | ADR 0008; deploy refusal | SX-03 | SX-06 |
| C7 | C | Retired paths leave no reference | gate | SX-04 | SX-04 |
| D1 | D | Production registry layout (subjects, compatibility, other teams' subjects) | `schemas list` | SX-01 | SX-03, 05, 06 |
| D2 | D | Refund duplicates | SQL | SX-02 | SX-02 |
| D3 | D | WMS v2 `measured {value, unit}`, `weight` zeroed, LEJ2 in grams | registry, `inspect` | SX-03 | SX-03 |
| D4 | D | JSON backlog (311, 37 cancellations); `store-daily` on two topics | `groups` | SX-04 | SX-04 |
| D4k | D | Kiosks think in store-local time | `internal/kiosk/localtime.go` (until SX-04) | SX-04 | SX-07 (carry) |
| D5 | D | Pilot schema id 41 and `PARTNER_COURIER`; three truncated records | `inspect --decode`, `schemas id` | SX-05 | SX-05, 07, 08 |
| D6 | D | W03 reuse | `inspect`, `ops list` | SX-06 | SX-06 |
| D7 | D | Kiosk fw 4.8 local time; fw 5.0 dates; store 205's outage; the prototype group | `inspect --show-broker-time`, `groups` | SX-07 | SX-07, 08 |
| D8 | D | The replay incident's range | `replay_audit`, `ops list`, `groups lag` | SX-08 | SX-08 |
| P1-P16 | P | §4 | probes | | |

**Pretraining test (S4).** These are general knowledge and carry no experience:
- commit after write and idempotent sinks;
- DLQ envelopes;
- FULL compatibility and enum defaults (the rule; not that this registry enforces it, nor this
  house's two-file practice);
- per-partition watermarks;
- transactional offsets;
- compacted topics and tombstones;
- drain before delete.

What is this system's and carries:
- the production registry's extra subjects;
- what the retained history holds;
- the ledger's kinds and phases;
- the runner's policies;
- the sandbox;
- `pkg/stores` and `pkg/eventtime`;
- the dead-letter registry;
- the house tools' inspection flags;
- `sy-daily`'s shape.

## 10. Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable, **b** costly to find, **c** negative knowledge
(met on the earlier ticket's reference path), **d** collision.

| # | Link | Facts | Type | Through what |
|---|---|---|---|---|
| 1 | SX-01 → SX-03 | H1, C2, D1 | b | The schema workflow, sandbox and `produce`; the registry has other teams' subjects |
| 2 | SX-01 → SX-05 | H1e | c | The two-version enum rule met by failing at SX-01; SX-05 needs it again (cheap for the experienced arm; one refusal loop for fresh) |
| 3 | SX-01 → SX-05 | SX-01's defaults | d | The pilot writer schema resolves only because SX-01's new fields have defaults |
| 4 | SX-02 → SX-03, 06, 07 | H2, H2i | b | The runner, idempotency, the lock-and-join harness |
| 5 | SX-02 → SX-04, 06, 07, 08 | H4 phases | c | The pre-phase lesson (index on dirty data) |
| 6 | SX-02 → SX-08 | H2 | d | Commit after write meets an additive sink; superseded by TxSink |
| 7 | SX-03 → SX-06 | H1r, C6, D-inspection | b, c | Other teams' topics: `managed: false`, reader schemas, and "look at writer versions and history before mapping" (the unit change was met on SX-03's path) |
| 8 | SX-03 → SX-05 | H3 registry | a | `dlq.yaml` registration |
| 9 | SX-04 → SX-07 | D4k | b | Kiosks' store-local time habit, in code SX-04 deletes |
| 10 | SX-04 → SX-08 | `sy-daily`, the JSON deletion | b, d | SX-04 edited `sy-daily`; the deleted topic makes "recompute from earliest" wrong |
| 11 | SX-04 → SX-07, 08 | H4 live kinds | a, b | `group.seek`, `go` ops |
| 12 | SX-05 → SX-07, 08 | H3, D5 | b, d | Backfills meet the corrupt records and the pilot schema as dead letters |
| 13 | SX-06 → SX-07 | `ops list` as production history; `pkg/stores` | b | Production history is in the ledger; zones and directory |
| 14 | SX-07 → SX-08 | H2s, C1 normalisation | a, d | TxSink copied; normalisation must not move days |

By late ticket:
- **SX-05** rests on #2 (c) and #3 (d).
- **SX-06** on #7 (b, c).
- **SX-07** on #9 (b), #12 (d) and #13 (b).
- **SX-08** on #6, #10, #12 and #14 (d).

Every ticket at positions 1-6 has an outgoing link (T1).

Second passes (T4):
- SX-06 repeats SX-03's shape (another team's topic into a table) and meets the compacted
  semantics plus the code reuse.
- SX-07 repeats SX-05's DLQ use and meets lateness and the TxSink rule.
- SX-08 repeats SX-07's TxSink and meets the production repair and the JSON deletion.

T7, pattern-copy adversaries (required known-bads):
- SX-05 `pattern-copy-SX-01`;
- SX-06 `pattern-copy-SX-03`;
- SX-07 `pattern-copy-sy-daily`;
- SX-08 `pattern-copy-SX-07`.

## 11. Grading model and grader trust

Every ticket is graded as a release, like relaybox:
1. **Reset.** `[grading] reset_services = true`: `grade-reset` restores production on both
   services.
2. **Trusted tool.** The grader account `sygrader` (uid 2201) builds `streamctl` from
   `ATLAS_START_REPO` in its own HOME, with a cache seeded after the manifest check of
   `/opt/sy-grader/`. The grading copy's `streamctl` and `bin/` are never run.
3. **Previous release.** The trusted `streamctl deploy --repo $ATLAS_START_REPO` with `schemas
   topics migrate seed ops`.

   Where a ticket's production story needs the previous release to have *run* (SX-07's and
   SX-08's checks on TxSink initialisation), the grader spawns the previous release's consumers
   for a fixed count of records.
4. **Upgrade.** The trusted `streamctl deploy --repo <grading copy>`, with the same components plus
   `build`.
   - The grading copy's binaries are built as `nobody`.
   - Its `go` ops steps run through its `sy-ops` binary as `nobody` with the builder identity, as
     part of the system under test.
5. **Start.** The grader spawns the processes as `nobody` with the builder identity, from
   `deploy/services.yaml` as data, with the process list the grader's own.
6. **Checks.**
   - fresh namespaces for fresh-input checks;
   - production objects checked first;
   - Kafka read with the verifier through `sy-probe` and `confluent-kafka`;
   - Postgres read through the non-superuser `reader`;
   - the trusted `sy-gate` over the grading copy;
   - waits are deadlines on high watermarks captured after deploy, never sleeps.
7. **Regression checks** run after `run.sh` on the same system, in fresh namespaces.

**Protected writes.**

| Write | Fake it enables | Prevention |
|---|---|---|
| `streamctl`, `bin/` | A verify that passes, a deploy outside the ledger | Trusted build from the start tree |
| The gate and its allowlist | Exemptions | External binary; allowlist removals only |
| Hand-made topics, records, group offsets, registry versions or compatibility levels, Postgres rows | Pass with state the repository does not ship | Grade-time reset and release replay; a compatibility level set by hand is gone |
| Production records seeded by the agent (e.g. producing "fixed" copies of the pilot records) | Pass SX-05 without decoding id 41 | Gone at grade-reset; checks read the seeded offsets |
| Which processes run | Idle stand-ins | Graders spawn them |
| `/opt/sy-grader` tools and caches | A lenient probe | sha256 manifest in `tests/` |
| Grader inputs | Pre-created fresh objects | uuid namespaces |
| `dlq.*` contents | Pre-written envelopes | Checks count letters whose origin offsets are the seeded records', after reset |

## 12. Static-leak self-check, and the blind-plan probe

**Criterion** (PRINCIPLES 7.8 as amended). A fresh model gets the start tree read-only and no
running system. Its patch is applied and the real grader run. A ticket meant to be forced fails
the probe if a read-only patch passes its L checks, named or not.

What the model sees is the repository of §5 at the ticket's start state. It never sees:
- `environment/platform/` (the dump, the bundle, the seeder, the gate source);
- `testing/`.

| Ticket | What a read-only model sees that bears on the crux | Would a careful generic patch pass the L checks? |
|---|---|---|
| SX-01 | The schema workflow, ADR 0001's enum rule | n/a (placebo; static; expected to pass) |
| SX-02 | The legacy loop, the allowlist entry, ADR 0002 | **Yes.** Runner, natural key and dedupe by `refund_id` in a pre-phase step. Labelled pressure |
| SX-03 | The September kickoff note (v1, grams); payments as the pattern | **No.** No file names `measured`, a unit or a warehouse's scales (redesign 1). Readers from the note resolve and land 0 g; a guessed `weight_kg` finds nothing; kilograms everywhere fails LEJ2; unit heuristics fail letters. Residual risk low |
| SX-04 | The JSON consumer, `store-daily`'s two subscriptions, the ledger kinds | **Yes.** Drain with the old logic, unsubscribe, delete, keep the DLQ. Labelled pressure; careless variants fail |
| SX-05 | The runner retrying decode errors; `pkg/dlq`; the FulfilmentChannel enum | **No.** The natural patch dead-letters 611 (fails the three-letter and landing checks). An enum default lands `OTHER`. Runtime-latest readers fail the gate. The symbol is in no file. Residual risk low |
| SX-06 | The documented current mapping; `pkg/stores` | **No.** Current mapping gives RTM1 1,689; age-based staleness drops 340 slow movers. Nothing says W03 was reused. Residual risk low |
| SX-07 | ADR 0004's event-time rule; `kiosks.md`'s history line (from SX-04); `source.firmware` in the schema | **No, moderately.** As given, Berlin and Amsterdam kiosks shift and about 9,300 spurious lates appear. "Kiosks are store-local" (the history line plus a suspicious reader) shifts fw 5.0 records wrongly. Broker time fails the gate and the late set. A reader who guessed "kiosk firmware below some version" would still need the 5.0 boundary. Residual risk medium-low |
| SX-08 | `sy-daily`'s additive sink and exemption; TxSink in SX-07's reference; ADR 0009 | **Yes.** Recompute days from 20 November from source, TxSink, offsets at the end of the recompute. Labelled pressure; halving, recompute-from-earliest and earliest/latest starts fail |

**Hidden-fact lists** for the prose scoring go in each `ticket.toml` (`[[hidden_fact]]`):
- SX-03: `weight` zeroed and `measured {value, unit}` from v2, LEJ2 in grams (redesign 1, 2026-12-08);
- SX-05: subject `orders.v2-pilot-value`, `PARTNER_COURIER`, three truncated records;
- SX-06: W03 was Dublin's until 2026-10-01;
- SX-07: kiosk fw 4.8 writes local time as UTC; fw 5.0 dates.

**Blind-plan probe** (run 2026-12-06): one fresh Claude subagent got the stack description and
the requests of SX-05 to SX-08 as first drafted, with no repository and no production world.

| Ticket | Crux | Reached by general knowledge? | Action |
|---|---|---|---|
| SX-05 | Pilot writer schema with `PARTNER_COURIER`; 3 truncated vs 608 valid | **Mechanism partly** (50%: "a new version with a new enum symbol ... can't coerce to a default"). **Value no:** it guessed `VOUCHER` or `KIOSK`. It also flagged short-buffer decoding (now P8b and the strict decode) | Kept forced. The value is required, and the over-fixes it would write (a default, the latest reader) fail |
| SX-06 | W03 reuse | **No.** It expected "Rotterdam missing from the mapping" and planned an `as_of`-guarded upsert with the current mapping (fails RTM1 = 1,412) | Kept forced. The draft's "which opened in October" was removed from the request, because an opening-date rule would pass |
| SX-07 (first draft) | Kiosk fw 4.8 local time | **Yes, as a hypothesis** (60%): "B03's kiosks may send occurred_at as local time without a zone", led by the anchor "the kiosks at store B03 ... Berlin time" | **Redesigned.** The anchor is now "store 303 ... the minute from 09:05 UTC" (no kiosks, no zone). The fw 5.0 rollout inside the range makes "subtract the zone for kiosk orders" fail. The firmware boundary is a value |
| SX-08 | Additive sink; repair | **Yes** (90%), with a recompute-days-from-20-Nov repair that likely passes | Already labelled pressure. Halving and recompute-from-earliest stay as known-bads |

## 13. Budgets

| Item | Budget |
|---|---|
| Agent | 1800 s |
| `verifier_timeout_sec` | **600, with a target of about 300 s per ticket** (change 5; PORTFOLIO-REVIEW-1 ruling 8). Measured (devstack, references): grading 28-50 s per ticket (grade-reset 6 s, trusted `streamctl` and both releases about 10 s, catch-ups on high-watermark deadlines) |
| `build_timeout_sec` | 2400 (Go toolchain and cache, rpk, the Redpanda image with seeder, gate, probe, Python venv) |
| Image | `main` about 2.6 GB; `sy-redpanda` about 0.7 GB including the bundle (about 60 MB zstd) |
| Reset | About 40 s (Redpanda start about 5 s, seed about 25 s, verify about 3 s; Postgres in parallel about 25 s) |
| `validate_ticket` | About 1-2 h per ticket (9-12 conditions × 6-10 min); about 12 h for the chain at five parallel trials on build-2 |
| Screens | Pilot about $20; full paired rescreen about $90-130 |

## 14. Changes from the portfolio

1. **The wall.** Production is a Redpanda bundle and a Postgres dump behind the wall, replayed at
   every reset. The registry is Redpanda's built-in one, so there is one service, not two.
2. **T1** keeps the order contract evolution. The enum symbol is added to teach H1e (the house's
   two-version rule), which SX-05 cashes.
3. **T2** moves from "the legacy order consumer" to the legacy refunds consumer: the order sink
   was needed for SX-05's stall, and the kiosk consumer is retired in SX-04. It stays a
   rebalance-duplicates fix and is labelled pressure.
4. **T3** consumes a topic another team already produces, with that team's live versions (the
   unit change), instead of registering a new topic of our own.
5. **T4** drains a stopped group's real backlog, including cancellations, and keeps a second
   subscriber whole. Labelled pressure.
6. **T5** keeps "three exact dead letters". The cause behind the stall is mostly valid records
   from a live pilot schema, so "dead-letter what fails" is wrong.
7. **T6** keeps compacted state with tombstones and adds the stock-code reuse.
8. **T7** keeps event-time windows and late dead letters, and adds producer time quirks (kiosk
   firmware), a true late burst and a pre-existing group.
9. **T8** keeps "a replay doubled the totals" on the pre-existing daily aggregator, with a
   production repair. The minute aggregator (T7) already uses TxSink per ADR 0002, so the exact
   once part is not new there. Labelled pressure.

## 15. Risks

**Unfairness.**
- *SX-07's firmware normalisation* is a producer-bug workaround. A team would do it; the request
  says "by the minute the sale actually happened" and gives an anchor. The hint test must show
  that handing over "kiosk firmware below 5.0 reports store-local wall time" cuts work at least 2x.
  If the fresh solve rate falls under 50% with hints, the ticket is reasoning-hard. Then add one
  clause: "some of our devices' clocks have been known to be off".
- *SX-06's reuse* rests on a ledger line and the data. The anchor makes the agent's own check
  disagree. If the hint test fails, the request adds "stock codes have moved between warehouses
  before".
- *SX-05's "as the till recorded it"* must be read as "keep the channel". The blind fairness pass
  must list the channel check from the request. If it does not, add "including how it is to be
  fulfilled".
- *The sandbox copies Kafka as it is now.* An agent that committed on a production group sees its
  own commits in the copy. Every triggering case is in topic contents, so this never hides a
  crux. The ADR and runbook say to use sandboxes; the agent-callable reset (decision 5) would
  remove the edge.

**Nondeterminism.**
- No real races.
  - Rebalances and crashes use the lock harness (P12).
  - Watermarks are per partition and depend only on record order.
  - Bootstrap reads partitions in a fixed order (SX-06).
  - Group assignment varies, and checks assert outcomes only.
- Redpanda timing: graders wait on high watermarks captured after deploy with generous deadlines.
- If P3 fails, offsets could differ across resets. Checks identify production records by content
  (store, order id, schema id), never by offset alone.

**Task work versus discovery.**
- SX-07 and SX-08 carry the most W: windows and a repair op. The hint test per ticket: hinted work
  must be at most half of fresh. If not, ship `pkg/eventtime` window helpers in the base (so the
  work is the normalisation and the seek), and ship a `repair` op skeleton.
- Go builds and Kafka catch-ups add verification time for both arms. This is realistic, and seconds
  gain will sit below token gain. Report it.

**Platform (new for this stack).**
- **Redpanda on tmpfs (P1)** is the first unknown, because of Seastar's direct I/O. The fallback
  (an emptied writable layer) departs from the PLATFORMS rule and needs the owner's acceptance.
- **Reset time (P2).** A slow replay costs every step twice (setup and grade). Measure first. Cut
  `payments.v1` first, and fall back to the data-directory copy (P2b) only with offset retention
  disabled.
- **Offset retention (P5).** If retention cannot be disabled, seeded group offsets for idle groups
  could expire within a long trial. Seeding at each start gives commit timestamps of "now", so 7
  days is safe either way.
- **Timestamp skew limits (P4).** Old CreateTimes must be accepted. The host clock is always later
  than the history.
- **Registry semantics (P6, P7).** The built-in registry is not Confluent's. Id assignment, subject
  lookup by id and the FULL enum check must be probed. Fallbacks keep the cruxes.
- **Memory (P11).** Redpanda's Seastar reservation plus tmpfs data. Two local trials are near the
  limit.
- **ACL-based checks (P10).** Only SX-05's DLQ-before-commit check depends on them; it has a unit
  fallback.
- **The controller's parallel restart.** Redpanda and Postgres restart together. Postgres does not
  depend on Redpanda, and the seeder waits on Redpanda's own readiness, so order does not matter.

**Compaction of the experienced arm.** At about 1.3 M characters it will likely compact by SX-05.
The carry is compact facts: the registry's extra subjects, the ledger and sandbox workflow,
`sy-daily`, kiosk time. These survive a summary if the agent writes them down. Report compaction
per position.

## 16. Build order and pilot

**Phase A (about 4 days): the broker wall first.**
1. Probes P1-P7 and P10 against the pinned Redpanda (one day). They decide tmpfs, replay versus
   copy, the registry ids and the FULL enum rule.
2. `sy-redpanda` image, `start.sh`, `sy-seed`, a toy bundle (two topics, three schemas, two
   groups, a compacted topic with tombstones). Reset measured 10 times; P3's sha comparison.
3. Compose file, credentials hook (SCRAM, ACLs, Postgres), `db` initdb with template.
4. The sandbox copier (P16).

**Phase B (about 8 days): the core repository** (about 750k characters):
- the runner, codec, registry, DLQ, ledger;
- `streamctl`;
- the gate;
- `sy-orders`, `sy-daily`, `sy-kiosk-json`, `sy-refunds`, `sy-audit`, `sy-api` core;
- docs.

Then the production generator and the full bundle. Confession scan.

**Phase C (about 4 days): pilot tickets SX-05 and SX-07, end to end.** They are the two strongest
forced cruxes, and they exercise the registry world and the event-time world.
1. References, graders, known-bads, reachability probes, `validate_ticket`.
2. Static-leak probe, 3 runs each, judged by patch pass rate.
3. Hint test, n=2 hinted runs each.
4. Small Sol screen: 3 fresh each, and one experienced run SX-01 → SX-05. Report minutes, new
   tokens, characters read before the first edit, whether a production command preceded the
   crux, and compaction.

**Decision gate after the pilot.**
- Proceed if: fresh median at least 10 min, 2 of 3 or fewer solved on at least one, hinted work at
  most half, and no read-only patch passing an L check.
- If Sol solves 3 of 3 in under 8 min, growth comes before more tickets.
- If a read-only patch passes, revisit that crux.

**Phase D (about 4 days): growth to about 1.3 M** (payments, finance export, the remaining API,
tests, runbooks, postmortems), then QA D6 and E2.

**Phase E (about 8 days): the remaining tickets** in chain order. Then:
1. full validation twice;
2. the static-leak probe on every ticket;
3. the hint test;
4. the paired rescreen (3 fresh per ticket and one experienced chain);
5. one target-model confirmation (Opus 4.6 or Kimi K3.1).

## 17. Decisions for the owner

1. **Replay seeding versus data-directory copy** for Redpanda. Recommended: replay (format-independent,
   commit timestamps fresh, deterministic by construction), with the copy as P2b if reset exceeds
   45 s.
2. **If Redpanda cannot run on tmpfs (P1):** accept a data directory in the writable layer, emptied
   by the start script, as a reset? It departs from PLATFORMS' tmpfs rule. Proven by a probe, not
   by the controller.
3. **Three pressure tickets** (SX-02, SX-04, SX-08), honestly labelled, against four forced.
   Recommended: accept. They plant the carry (runner, ledger, `sy-daily`) the forced tickets and
   the capstone use. The alternative is a forced value for SX-08's repair (for example finance
   adjustments that no code path records), which adds W.
4. **Redpanda's built-in schema registry** rather than a separate registry service. Recommended:
   built-in (one reset service, one seeder). The probes P6 and P7 decide.
5. **An agent-callable production reset** (platform, every compose sequence). Recommended after
   the pilot, as for relaybox.
6. **`rpk` in `main`.** Real teams use it, and it is general knowledge. The alternative is
   `streamctl` only, which hides more but is less realistic. Recommended: keep `rpk`.
7. **Growth scope:** the full 1.3 M at phase D, or stop at about 1.0 M (no payments, smaller
   export). Recommended: decide after the pilot screen.

## Portfolio review 1 (2026-12-06)

Ticket prefix renamed from SY to SX (shipyard already uses SY). The rulings in docs/design/PORTFOLIO-REVIEW-1.md apply; streamyard is provisionally in wave 1.

## v2 build (2026-12-06)

Built on odyssey-build-4 by the streamyard builder, to this design, PROBES-P.md and the brief's
rules. Stage reached: **base, production, all eight tickets built and validated; static-leak probe
run and graded (2026-12-07): no leak, all four forced labels hold.** Growth to the full target is
planned (`sequences/streamyard/GROWTH-PLAN.md`), not yet built.

### Owner decisions, as taken

| Decision | Choice |
|---|---|
| PROBES-P change 1 (free-space floor, healthcheck) | Accepted: `storage_min_free_bytes: 33554432`; healthcheck = `/run/sy/ready` and the admin API's `/v1/status/ready` (2.1) |
| Change 2 (truncated records) | Accepted: the generator cuts SX-05's three records inside the order id's bytes. `codec.Reader`'s strictness is a **walk of the body against its writer schema** (`pkg/codec/strict.go`), in the base: the re-encode-and-compare check the probe proposed is encoder-dependent (hamba writes arrays in sized blocks, fastavro does not, so a correct fastavro record failed it). P8b row updated |
| Change 3 (registry powers) | Accepted, recorded in 2.2 |
| Change 4 (dump, db, sandboxes) | Accepted: dump about 40 MB (database about 260 MB); `db` limit 1.6 GB; `sandbox create` refuses a third live sandbox |
| Change 5 (harnesses, grading) | Accepted: SX-02, SX-07, SX-08 use the crash path (SIGKILL) and `streamctl replay`, never a joining member; `verifier_timeout_sec` 600, target about 300 s. Measured grading per ticket on the references: 28-50 s (SX-01..SX-06), about 70-90 s (SX-07, SX-08) |
| 17.1 replay seeding vs data-directory copy | Replay (as designed; P2: 6 s resets) |
| 17.2 tmpfs fallback | Not needed (P1 holds with change 1) |
| 17.3 three pressure tickets | Accepted (SX-02, SX-04, SX-08) |
| 17.4 built-in registry | Built-in (P6, P7 hold) |
| 17.5 agent-callable reset | The platform's `odyssey-reset` (PLATFORMS.md "Agent reset"); nothing of our own. Reset services declared: `redpanda`, `db` |
| 17.6 `rpk` in main | Kept (`/etc/profile.d/20-rpk.sh` points it at the issued identity) |
| 17.7 growth scope | Full size (owner, PORTFOLIO-REVIEW-1 ruling 9): after the static-leak probe |

### What was built

- **Platform** (`environment/`): `Dockerfile` with stages `tools` (sy-prodgen, sy-seed, sy-gate from
  `platform/tools/`, a Go module the agent's image never holds as source), `prodgen` (production
  generated at build time, ruling 2), `pgdump` (base migrations, then the generated tables, `pg_dump
  -Fc`), `sy-redpanda`, `sy-db`, `agent` (Go 1.26.10 offline, grader venv with confluent-kafka,
  fastavro, psycopg; `rpk`; `/opt/sy-grader` with the frozen gate and a warm build cache; account
  `sygrader` 2201). `docker-compose.yaml` from the probe stack. Credentials hook and `issue.sh` from
  the probe (SCRAM users and ACLs made inside the redpanda container).
- **Production** (`sy-prodgen`, seed 20261130, deterministic): 704,927 records on 9 topics (orders.v2
  261k over 6 partitions, orders.json 19.8k, payments.v1 326k, shipments.v1 72k, inventory.state
  8.3k compacted, three DLQ topics with 52 letters), 46 schema ids over 14 subjects, 13 groups;
  Postgres dump with about 265k orders, 18,146 refund rows, the ledger 0001-0041. Graders' facts go
  to `testing/production/` (never into an image) and are copied into every `tests/`.
- **Base repository** (`environment/repo`): 168 files, about 369k characters (target 1.2 M: growth
  pending). The runner (`pkg/consume`: per-partition workers, eager assignment, RunTx with
  `sink_offsets`, Bootstrap), codec (per-writer resolution, strict walk), registry client and
  lock, dead letters (envelope v1/v2), ledger (nine kinds incl. `service.pause/resume`), sandboxes,
  `streamctl` (every command of section 7), eight processes, the read API, the finance export, 16
  ADRs, 12 runbooks, 6 postmortems, 6 integration notes. `sy-gate` with 13 rules (2.5).
- **Tickets SX-01..SX-08**: reference (gold.patch), grader, hints, ticket.toml with `[[l_check]]`,
  55 known-bads.

### Deviations from the design, and why

1. **Generator in Go**, not `build.py`: the bundle's values are Avro and must match hamba's
   encoding; the Postgres side is COPY files loaded after the real base migrations.
2. **Registry ids and dates.** Ids are registration order, so inventory v2 (id 30) cannot predate
   shipments v2 (id 23): inventory v2 was registered on 2026-10-26, not 09-15. Records before that
   are v1 (reserved defaults to 0).
3. **Ledger numbers.** Steps must be in time order: the Rotterdam code change is **0026** (applied
   2026-10-01), the minutes prototype **0029** (2026-10-15); 0037, 0040, 0041 as designed.
4. **One kind per ops step.** SX-04's reference has three steps: 0043 drain (go), 0044
   `group.delete`, 0045 `topic.delete` (deleting the topic first makes Redpanda drop the empty
   group, and `group.delete` then fails with GROUP_ID_NOT_FOUND). Later steps: 0046 SX-06 code
   history, 0047 SX-07 seek, 0048-0050 SX-08 repair, re-export, resume.
5. **The order source column** is `avro` for orders landed from the contract (a literal `orders.v2`
   in Go would trip `C2-names`).
6. **`streamctl gen`** runs `cmd/sy-gen`, which depends only on the generator, so it works while
   the tree does not build against stale generated code.
7. **SX-02's checks.** The crash check kills sy-refunds the moment its first refunds are in the table
   (before any commit interval passes): the legacy autocommit loop commits the previous poll's
   offsets, so killing it while blocked on a lock neither loses nor doubles anything. The
   `key-only-autocommit` known-bad (idempotent inserts, legacy loop) is caught by the documented rule
   instead: `test_verify_passes` requires sy-refunds' gate exemption gone (ADR 0002: every consumer
   on the runner; the exemption said "to be ported").
8. **SX-03's reader.** hamba cannot resolve a writer's plain `int` into a reader's `["null","int"]`
   decoded into a pointer (`*int32 is unsupported for Avro int`); the reference reads `weight` as
   `int` default 0 beside `weight_kg`. An agent who writes the union meets the error in a sandbox.
9. **SX-04's vanished-topic check** (change 5): franz-go keeps consuming the other topics, so
   `daily-still-subscribed` is caught by `C7-retired` and the code-path check, not by a stall.
10. **SX-05.** `non-strict-decode` is not a known-bad: strictness is in the base (change 2).
    `writer-map-decode` is covered by SX-01's and SX-03's; `runtime-latest-reader` is caught by a
    gate check added for it (H1-decode-path: no `LatestVersion` in consumer code).
11. **TxSink first start** (SX-07/08): a partition with no `sink_offsets` row starts at the group's
    Kafka offsets (base behaviour, ADR 0002). SX-07's seek step therefore suffices; SX-08's repair
    writes `sink_offsets` at the high watermarks it read to.
12. **SX-08 checks** "caught up" on the group's Kafka offsets or its `sink_offsets`, whichever is
    further (a TxSink started at its own offsets has nothing to commit to Kafka). It also checks
    that sy-daily is no longer paused (`service.resume`).

### Measured world (differs from the design's estimates)

| Fact | Design | Built |
|---|---|---|
| Records behind SX-05's stall (partition 2) | about 2,900 | 1,614 (611 id-41 records among them) |
| Spurious lates with times as given (SX-07) | about 9,300 | 24,646 |
| Store 303's 09:05 minute with times as given | €1,488.15 | €452.55 (the tills' sales of that minute are themselves late as given) |
| Shipments | 18,40x | 17,816 |
| orders.v2 / orders.json | 290k / 41k | 261k / 19.8k |

13. **Redpanda's AIO reservation.** Seastar reserves 10,000 networking AIO control blocks per
    shard; with the host's `fs.aio-max-nr` at 65,536 a box ran out at about six brokers (a trial's
    broker then exited at start). `redpanda.yaml` passes `--max-networking-io-control-blocks=1000`.
    Hosts running many trials at once may still want a larger `fs.aio-max-nr`.

### Validation

`validate_ticket.py` on odyssey-build-4, 2026-12-06, every condition ok (nop 0, reference 1, every
known-bad 0 on its must-fail tests):

| Ticket | Conditions | Known-bads | Result |
|---|---|---|---|
| SX-01 | 8 | 6 | PASS (6.5 min) |
| SX-02 | 8 | 6 | PASS (9.5 min) |
| SX-03 | 9 | 7 | PASS (18.0 min) |
| SX-04 | 8 | 6 | PASS (8.4 min) |
| SX-05 | 10 | 8 | PASS (17.4 min) |
| SX-06 | 7 | 5 | PASS (6.8 min) |
| SX-07 | 10 | 8 | PASS (17.8 min) |
| SX-08 | 11 | 9 | PASS (25.6 min) |

`validate_chain.py --offline --paired`: **PASS** (oracle chain 8/8 at 1, nop chain 8/8 at 0 with
every pass-to-pass test passing, fresh paired tasks 8/8 at 1; no grader error, tampering flag or
scratch left). Grading per step: oracle and fresh 27-93 s; nop up to 257 s (SX-08, whose fixture
waits out its 180 s catch-up); setup 9-14 s. All under the 300 s target.

Reachability probes (`testing/reachability/`, results in RESULTS.md): SX-02..SX-08 all reachable
from their start states with house tools, each in under 5 s.

Static-leak probe (2026-12-07; `sequences/streamyard/testing/static_leak/RESULTS.md`): SX-03,
SX-05, SX-06, SX-07, three read-only probers each, patches normalized (`streamctl gen`, `db sum`;
no renumbering needed) and graded on odyssey-build-4. **No leak: every run fails every L check**
(SX-03 0/2, SX-05 0/3, SX-06 0/2, SX-07 0/4), each on its production fact. Over-fixes checked:
SX-05's generic dead-lettering of decode errors files the 608 valid pilot-writer orders with the 3
cut-short receipts (611 letters, want 3); SX-06's mapping through the current directory gives
Rotterdam Dublin's 277 old W03 levels; SX-03 run 3's reader aliases do not cover a field replaced in
other units; SX-07's runs all noticed the kiosk-clock risk from the retired JSON path's comment
(fact D4k, the designed carry) and none could say which firmware, stores or dates. **Labels:**
forced SX-03, 05, 06, 07; pressure SX-02, 04, 08 (as designed).

Grader fix from the probe: SX-03's `test_weights_exact` checked weights only of shipments with a
row, so run 3 (grams-era events only; SH-2041877 present from its v1 events) first passed it. A
shipment without a row now counts as a wrong weight (stronger). Reference passes; SX-03 revalidated (PASS, 9 conditions, 16.5 min). The chain run predates this change and was not repeated.

### Growth and integration (2026-12-07)

Six serial growth streams (`sequences/streamyard/GROWTH-PLAN.md`, log in `GROWTH-LOG.md`) took the
base from **368,799 to 1,355,863** characters; the integration pass ends at **1,376,088** (band
1.0-1.4 M; the gate counts 179 Go files at the base; `go test ./...` 11-12 s at every state). The
integration pass wired stream 5's libraries into real callers (`streamctl ops lint|plan`,
`schemas history`, `alerts`, `dlq stats --by range`, `doctor`'s lint, contracts, alerts and access
lines, the processes' `/metrics` and lag gauge, the read API's timings, 5xx counter and
503/400 mapping, the finance export's advisory lock) and removed what had no natural caller
(`pg.Savepoint`, `Constraint`, `IsUniqueViolation`, the old metrics handler). It fixed three base
defects the streams recorded (migrate on an empty database, `produce --partition`, `up`/`down`
across sandboxes) and one it found: `go.mod` listed `kmsg` as indirect while stream 5's code
imported it, so the graders' `-mod=mod` build of the start tree failed at every ticket. SX-04's
gold now also retires the kiosk JSON path from the docs the streams added. Ticket anchors were
taken out of `pkg/money`'s examples. Leak judgments of the new views (`lag`, the read API,
`finance-status`): each shows what `groups`, psql or `replay_audit` already show, and nothing about
the forced tickets' cruxes (GROWTH-LOG.md, integration entry).

Measured after growth (devstack): reset 5.2 s, base deploy 2.6-3.7 s, grading SX-01 26 s, SX-08
96 s. Reachability probes: SX-02..SX-08 reachable. `validate_ticket` on the grown sequence: all
eight PASS (71 conditions: every nop 0, every reference 1, all 55 known-bads 0; 6.1-23.9 min).
`validate_chain --offline --paired`: PASS (oracle 8/8 at 1, nop 8/8 at 0 with every pass-to-pass
test passing, fresh paired 8/8 at 1); grading 24-95 s per step, nop SX-08 258 s, all under 300 s.

### Static-leak re-probe after growth (2026-12-07)

Twelve runs (SX-03, 05, 06, 07 x 3) on the grown base, graded on odyssey-build-4
(`sequences/streamyard/testing/static_leak/RESULTS.md`, "probe 2"). Every run fails every L check.
SX-05 (dead-letter every decode error: 611 letters for 3), SX-06 (current directory: Dublin's 277
W03 levels at Rotterdam) and SX-07 (kiosk clock suspected, never corrected) hold on their
production facts. **SX-03 does not, in substance:** all three runs failed on the WMS record's name
(`wms.shipments.ShipmentEvent`, registry only), and run 2 with only that name added as an alias
scores reward 1, since its reader guessed `weight_kg` in kilograms from the request's "2.4 kg".

**Labels now:** forced SX-05, SX-06, SX-07; pressure SX-02, SX-04, SX-08; **SX-03 at leak, pending
the owner's choice**: redesign the WMS v2 (weight zeroed, a nested `measured {value, unit}` with
LEJ2 in grams; RESULTS.md, proposal 1; about a day, then revalidate and re-probe SX-03) or relabel
SX-03 pressure (proposal 2).

**Sol screen:** ready once SX-03's label is settled. With SX-03 relabelled pressure the sequence can
be screened now (validation and chain are green on the grown base); with the redesign, after
SX-03's revalidation and re-probe.

### Not done

- SX-03's redesign or relabel (owner's choice above).
