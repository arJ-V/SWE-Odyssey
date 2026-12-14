# featurely

<!-- sequence: featurely | ticket prefix: FT | tool: featctl -->

| | |
|---|---|
| Sequence id | `featurely` |
| Ticket prefix | `FT` |
| Tool | `featctl` (`bin/featctl` and the `featctl/` package, Python, no install step) |
| Language | Python 3.12, SQL (DuckDB dialect) |
| Platform | `compose` ([PLATFORMS.md](../PLATFORMS.md)) |
| Services (reset every step) | `redis`: Redis 7.2 (online store); data, ACL file and admin password on tmpfs |
| State in main | DuckDB 1.1.3 file (offline store) and the landing area under `/var/lib/featurely`, wiped and rebuilt by `bin/featctl deploy --all` |
| Time budget | 1800 s per ticket |
| Status | built and validated; hardened 2026-12-05 (section "Hardening (2026-12-05)") |

An in-house feature store for the ML teams of an online grocery-delivery service. Upstream services
drop event batches (orders, cancellations, refunds, app sessions, support tickets) into a landing
area. An offline materializer loads them into DuckDB and computes, for every published batch
feature version, one **run** per UTC day: the value for every customer with activity in its
window, as known at that day's cutoff. The online serializer writes the run in force into Redis
through a house key encoder and value codec; a streaming consumer keeps short-window counters
fresh between nightly runs; the serving SDK reads both back and fills missing values by each
version's policy. A training-set builder joins label files to feature values. Consumers: a churn
scorer (Growth ML), a rules engine (Risk), an ops board, and a legacy CSV export the scorer still
reads. Risk's own Go service also reads the store directly, at the **slots** (where each version's
value and its cutoff live) that the registry lock records.

The sequence adds a feature through the whole procedure, makes training sets point-in-time
correct, fixes a published streaming counter in place, retires the CSV export, adds streaming
customer features, finds why serving drifted from training after a model rollout, serves two
versions of one feature side by side, and ends with an incident latent in the versioned key
layout of ticket 7.

**What carries.** Point-in-time joins, training/serving skew and delimiter collisions are general
ideas. What the experienced agent carries is how this store works, met on the reference path of
earlier tickets: a published version's definition and slot are pinned by the lock, so changing
either fails the gate and deploy until the version is amended (FT-03, again for six versions in
FT-06); deploy then rebuilds or restates only what changed (FT-03, FT-05); a batch value's
currency must be readable from the online store alone, at the slot the lock records (FT-06); the
SDK fills by rules of its own (FT-04); consumers must read filled values (FT-04); member profiles
are customers whose ids contain `:` (FT-04).

## Components at the base

| Component | What | Role |
|---|---|---|
| Landing area | `$FEATURELY_LANDING/<source>/manifest.jsonl` and `batches/<batch_id>.jsonl`; sources `orders`, `refunds`, `sessions`, `support` | The only input. Protocol in ADR 0005 (D1) |
| Offline store | DuckDB file `$FEATURELY_HOME/offline.duckdb`: `raw.events`, `raw.batches`, staging views `stg.orders`, `stg.refunds`, `stg.sessions`, `stg.support` (test accounts dropped), run tables `snap.<name>__v<k>(entity_id, as_of, value)`, `meta.runs(ref, as_of, computed_at, definition_sha, rows)` | History; every value a training set may use |
| Feature registry | `registry/features/<name>.yaml` (versions inside), `registry/views.yaml`, `registry/entities.yaml`, `registry/consumers.yaml`, `registry/registry.lock`, `registry/key_vectors.yaml` | Definitions, publishing, slots, readers, key vectors |
| Offline materializer | `featurely/offline/` (`db.py` house connection, `ingest.py`, `staging.sql`, `known.py`, `runs.py`, `materialize.py`) | Ingest by `batch_id`; runs for missing cutoffs in the 60-day retention |
| Point-in-time joiner and training-set builder | `featurely/training/` (`labels.py`, `pit.py`, `build.py`, and `pit_asof_prototype.py`, an abandoned per-entity ASOF prototype) | `featctl build-train-set`. At the base it attaches each customer's row from the latest run to every label |
| Online serializer | `featurely/online/` (`keys.py` encoder, `codec.py`, `materialize.py`, `inspect.py`) | Writes the run in force into Redis hashes |
| Serving SDK | `featurely/sdk.py`, `FeatureClient.get(entity_ids, refs, *, fill=True)` and `FeatureClient.entities(view)` | The only supported read path for repository code; reads Redis and the repository, never the offline store |
| Streaming consumer | `featurely/stream/` (`consumer.py`, `rebuild.py`, `handlers/<name>_v<k>.py`; `api.py` is platform-owned) | `featctl stream`. At the base one streaming version, `zone_orders_today@1`, counted by `handlers/zone_orders_today_v1.py` |
| Parity check | `featurely/parity.py` | `featctl parity-check` (H5) |
| Consumers | `consumers/churn_scorer/` (model `models/churn_v4.json`; reads the CSV export), `consumers/risk_rules/` (reads the SDK; `rules.yaml`: `refund_abuse` is refunds in 90 days of at least 5, `small_basket_refunder` is at least 3 refunds and an average basket under 2000), `consumers/ops_board/` (reads `zone_orders_today@1`) | `featctl run churn_scorer --date D`, `featctl run risk_rules --order JSON`, `featctl run ops_board` |
| Legacy CSV export | `legacy/csv_export/` (`export.py`, `cli.py`, `columns.yaml`), registered as the plugin command `featctl export-csv` in `deploy/commands.yaml`, job `csv-export` in `deploy/schedule.yaml` | Dumps the `customer_core` and `customer_refunds` views to `$FEATURELY_HOME/exports/customer_features_<YYYYMMDD>.csv`: owners only, filled by each version's policy through `featurely.policy`, in dollars and capped; the churn scorer is its last reader (ADR 0008) |
| Legacy paths | `featurely/legacy/online_v0.py` (reader of the pre-encoder key format `feat:<entity>:<feature>`), `tools/backfill_v0.py` (pre-registry backfill that ignores landing times), `featurely/training/pit_asof_prototype.py` | Mislead a blind search; named in known-bads of FT-04, FT-01 and FT-02 |
| Tool (platform-owned) | `bin/featctl`, `featctl/` (command line, deploy driver, child runner, plugin loader), `gate/` (the chain template's engine and `gate/rules/`), `featurely/stream/api.py` | Owned by the platform team (`.github/CODEOWNERS`, README, ADR 0001, a header in each file): feature work never changes it. Graders run the start tree's copy (Grading model) |
| Docs | `docs/architecture.md`, `landing.md`, `registry.md`, `consumers.md`, `features/catalog.md` (with a glossary: "standing order"); ADRs 0001-0008; runbooks | One ADR per mechanism; runbooks for new features, fixing a published feature, the online store, streaming, training sets, the CSV export, on-call |

### Feature versions at the base

| Ref | View | Mode | dtype | Window | Policy | TTL | Read by |
|---|---|---|---|---|---|---|---|
| `customer_avg_basket_30d@1` | `customer_core` | batch | float64 (minor units) | 30 days | constant 4150.0 | 48h | CSV export, `risk_rules` |
| `customer_days_since_last_order@1` | `customer_core` | batch, deprecated, offline only | int | all history | null | 48h | nobody |
| `customer_days_since_last_order@2` | `customer_core` | batch | int | all history | constant 365 | 48h | CSV export |
| `customer_sessions_30d@1` | `customer_core` | batch | int | 30 days | zero | 48h | CSV export |
| `customer_support_tickets_90d@1` | `customer_core` | batch | int | 90 days | zero | 48h | CSV export |
| `customer_refunds_90d@1` | `customer_refunds` | batch | int | 90 days | zero | 48h | CSV export, `risk_rules` |
| `zone_orders_today@1` | `zone_demand` | streaming, online only | int | current UTC day | zero | none | `ops_board` |

The catalog describes `zone_orders_today@1` as "standing orders placed in the zone during the
current UTC day"; the glossary defines a standing order as one placed and not cancelled, as known
at the moment. Planted at the base: the zone handler ignores cancellations (FT-03); the SDK's
batch fill turns a `constant` policy into 0 (FT-04); the SDK's `get` gives every missing streaming
value 0 (FT-05); the online path never makes a value missing and keeps one cutoff per hash
(FT-06). See "Planted defects".

### `featctl` at the base

| Command | Does | Pinned for graders |
|---|---|---|
| `deploy --all \| --component NAME...` | Components in order: `landing` (delete `$FEATURELY_HOME` entirely, then write the seed landing area), `offline` (ingest, staging, missing runs, restatement; refuses a published version whose definition or slot differs from the lock), `online` (key-format migration, then the run in force of every online batch version), `stream` (apply every landed batch not yet applied; rebuild every streaming version that is new or whose definition or slot changed) | yes (the platform's deploy entry point) |
| `validate [--json] [--rule ID]` | Static gate, H1-H4 | exit code, line format |
| `registry list \| show REF [--json] \| consumers [--json]` | Read the registry and lock | `show --json`, `consumers --json` |
| `publish REF [--amend REASON]` | Lock a version, or amend a published one (H2) | |
| `materialize [--offline] [--online] [--ref REF]... [--cutoff ISO]` | Offline: runs for missing cutoffs up to `--cutoff` within the retention. Online: load the run in force at the clock | `--offline --ref --cutoff`, `--online` |
| `build-train-set --labels CSV --refs REF[,REF...] --out PATH [--format parquet\|csv]` | Training sets: label rows in input order, `label_time` as UTC, one column per ref named `<name>__v<k>` | yes |
| `parity-check [--at ISO] [--sample N] [--ref REF]...` | H5 | exit code, `MISMATCH` lines |
| `stream [--once] [--rebuild REF]` | Streaming consumer; `--rebuild` recomputes one version's counters from the landing area up to the consumer's position | `--once`, `--rebuild` |
| `inspect ENTITY [--view V] [--raw]` | Keys and decoded values of one entity | no |
| `landing ls [--source S] \| show BATCH_ID` | The landing area | no |
| `schedule list [--json]` | `deploy/schedule.yaml` | `--json` |
| `run CONSUMER [ARGS]` | `consumers/<name>/main.py` | `run churn_scorer --date D`, `run risk_rules --order JSON`, `run ops_board` |
| plugin commands | Subcommands the system registers in `deploy/commands.yaml` (at the base: `export-csv`, `legacy/csv_export/cli.py:main`) | FT-04 checks that `export-csv` is gone |

State lives outside the repository: `$FEATURELY_HOME` (default `/var/lib/featurely`) holds
`offline.duckdb`, `landing/`, `exports/`, `scores/churn/<YYYYMMDD>.jsonl`, `train/` and the DuckDB
home `duckdb/` (P18). Redis comes from `FEATURELY_REDIS_URL`, or from the file named by
`FEATURELY_REDIS_URL_FILE`.

### Tool and system boundary

The tool is `bin/featctl`, the top-level package `featctl/` (command line, deploy driver, child
runner, plugin loader), `gate/` and `featurely/stream/api.py`, the handler API. It is owned by the
platform team: `.github/CODEOWNERS` names them, the README and ADR 0001 say feature work never
changes it, and each of its files opens with that header. The rest of the repository is the system.

The tool never imports the system. It runs each system entry point in a child process
(`python -I -m featctl.child <entry point> <JSON arguments>`, with the repository on the child's
path), reads the child's JSON result, and takes every decision itself: which runs to restate,
which streaming versions to rebuild, whether to refuse a version, whether to migrate the key
format, and the gate's verdicts. It hashes definitions from the files directly and reads Redis
with its own client. Rules that need values only system code can compute (slots, vectors,
encoder outputs, the SQL contract) get them from a child. The entry points, part of the house
contract (ADR 0001, `docs/architecture.md`), are:

```
featurely.offline.materialize.run_offline(cfg, refs=None, cutoff=None)
featurely.online.materialize.run_online(cfg, refs=None)
featurely.stream.consumer.run_once(cfg)            featurely.stream.rebuild.rebuild(cfg, ref)
featurely.training.build.build(cfg, labels_path, refs, out_path, fmt)
featurely.parity.check(cfg, at, sample, refs) -> Report
featurely.sdk.FeatureClient(cfg).get(entity_ids, refs, fill=True), .entities(view)
featurely.online.keys: online_key(view, entity_id, version=1), bucket_key(view, entity_id, version=1),
                       state_key(name, *parts), decode_key(key), slot(ref_spec), KEY_FORMAT
consumers/<name>/main.py: main(argv) -> int        plugin commands: <module>:<function>(argv) -> int
```

## Platform and deploy

Compose platform ([PLATFORMS.md](../PLATFORMS.md)). `redis` is the only reset service. Everything
else runs in main. Sequence-side work the build provides under `environment/platform/` (nothing
in `scripts/atlas` changes):

1. **Redis entrypoint** (`platform/redis/entrypoint.sh`, read-only bind mount, the service's
   `command`). At every start it generates an admin password from `/dev/urandom` into
   `/run/redis/admin.pass` (tmpfs, mode 0600), writes `/run/redis/users.acl` with
   `user default off`, `user platform on >$ADMIN ~* &* +@all`, `user builder off` and
   `user verifier off`, and runs `redis-server --aclfile /run/redis/users.acl --save ""
   --appendonly no --dir /data`. `/data` and `/run/redis` are tmpfs, so a restart is a reset and
   no password exists outside the container.
2. **Authenticated healthcheck.** `redis-cli --no-auth-warning --user platform --pass
   "$(cat /run/redis/admin.pass)" ping`, from inside the container, interval 1 s.
3. **Credentials hook** (`platform/credentials`, executable, run by the controller).
   `issue <builder|verifier> <dir>` runs `ACL SETUSER <user> on resetpass >$ODYSSEY_SECRET ...`
   through `docker exec "$ODYSSEY_SERVICE_REDIS"` as `platform`, then writes `credentials.env`
   (`FEATURELY_REDIS_URL=redis://<user>:<secret>@redis:6379/0`) and, for the builder, `redis_url`
   (main's `FEATURELY_REDIS_URL_FILE=/shared/agent/redis_url` points at it).
   `revoke verifier` runs `ACL SETUSER verifier off resetpass` and `CLIENT KILL USER verifier`.
   Builder rules: `~fl:* resetchannels +@all -@dangerous -@admin` (no `KEYS`, `FLUSHDB`,
   `FLUSHALL`, `CONFIG`, `DEBUG`, `ACL`, `MONITOR`; P10). Verifier: `~* &* +@all`.
4. **Deploy wipes main's state.** `deploy --all` starts with the `landing` component, which deletes
   `$FEATURELY_HOME` (offline store, landing area, exports, scores, training sets, DuckDB home)
   and writes the seed landing area, so the experienced arm, whose main container persists, starts
   every ticket from the same state as the fresh arm. Graders never run `--all` against
   `/var/lib/featurely`; they use sandboxes.
5. **main's environment.** `TZ=America/Chicago` (the batch hosts run in the team's zone; ADR 0002
   says not to rely on it), `FEATURELY_NOW=2026-03-02T06:00:00Z` (the sandbox replays a frozen
   copy of the week of 2 March 2026; `featurely.clock` reads it),
   `FEATURELY_HOME=/var/lib/featurely`, `FEATURELY_REDIS_URL_FILE=/shared/agent/redis_url`.
6. **DuckDB home (P18).** `featurely.offline.db.connect()` creates `$FEATURELY_HOME/duckdb` and
   runs `SET home_directory` to it before anything that loads ICU; the graders' harness gives each
   `nobody` call an existing `HOME` as well.

**BUILD phase 2 (2026-12-05), deviations from the text above** (the other build choices are in
`sequences/featurely/README.md`):

- Deploy's `landing` component also unlinks the streaming consumer's bookkeeping in Redis
  (`fl:_sys:cursor:*`, `fl:_sys:applied:*`, `fl:_sys:built:*`), which described the landing area it
  replaces, so `deploy --all` converges even when Redis was not reset (in a trial Redis is reset at
  every step, so setup's deploy is unaffected).
- `H3-distinct` compares the pairs where versions write their values (value fields, counter fields);
  the cutoff field is left out, since at the base every batch version of a view shares `_ts` by design
  (the FT-06 planted defect).
- The healthcheck passes the admin password in `REDISCLI_AUTH` rather than `--pass` (the same check,
  without the password among process arguments).

**Build decisions (2026-12-05, after phase 2):**

- **The graders' interpreter is their own, read-only.** Graders never run the trusted `featctl`, or
  the system through it, with main's `/opt/featurely-venv`, which the agent can change (DESIGN_RUBRIC
  G4). The compose file adds a service `grader-tool` (the Dockerfile's `grader-tool` target, no
  network) that copies a standalone CPython 3.12.8 (python-build-standalone 20241219, linked against
  nothing but the C library, pinned by sha256) with the store's pinned libraries, and the frozen base
  tool with its manifest, into the named volume `grader-tool`; main mounts it read-only at
  `/opt/featurely-grader` (duckhouse P22/P23). Graders run `/opt/featurely-grader/python/bin/python3
  -I -B`. The agent keeps `/opt/featurely-venv`. The platform probe checks that the volume is
  read-only to root and that a tampered `/opt/featurely-venv` changes nothing graders do.
- **The seed ends before the clock.** Events end at 2026-03-02 05:29:59Z (not 05:59Z) and the last
  batch closes at 05:30Z, so every seed batch lands before `FEATURELY_NOW` (06:00Z). No ticket needs
  future-dated seed data: graders write their own landing areas, with batches that land after the
  moment they check where a check needs them (FT-05's unstreamed batch, FT-03's live batches).
- **FT-06** gets one more check and known-bad (REVIEW-4, G3): in the night-without-jobs sandbox, at a
  moment between `D-1` 00:30Z and `D` 00:00Z, `customer_support_tickets_90d@1` still serves run
  `D-2` (in force until `D-2` + 48h); known-bad `drop-older-runs`, a materializer that drops a
  version whose run in force is older than the newest cutoff in its hash, serves it as missing then.
- **Rule for every request (coordinator, 2026-12-05): no hidden requirements.** Every outcome a
  check grades is in the request, in the requester's voice, naming the outcome and never the
  mechanism: no module, file or component the fix belongs in.
- **BUILD phase 3, FT-01 to FT-04 (2026-12-05).** Where a check grades an outcome the design's
  request text leaves implicit, the built request states it: FT-01's says a customer has a value at a
  cutoff only with a standing order or a refund in the window, and reads 0 online otherwise (the
  history check compares which customers are absent); FT-03's says test accounts never count
  (`test-cancellations`); FT-04's says Risk's rules must keep seeing the same values the scorer does
  (`zero-remap`). FT-02's zone check passes at the base (the base output ignores offsets whatever the
  zone), so it is pass-to-pass. FT-03's lock check asks for more amendments than the start tree, not
  exactly one. FT-01's `draft` known-bad is a version marked published but never locked (deploy
  refuses it); `backfill-v0` is a draft whose history went to `backfill_v0` tables. FT-04's
  `zero-remap` maps a 0 basket to 4150, and 0 days to 365 only when the basket is missing too: a
  plain 0-to-365 remap also changes customers who ordered in the last day (0 days, legitimately), so
  it fails the scores check as well and would not show that the risk check is needed; the exact remap
  matches every score and fails only the risk check. Graders give each sandbox a Redis database of its
  own (1 to 8 in these four), flushed with the verifier.
- **BUILD phase 3, FT-05 to FT-08 (2026-12-05).**
  - Requests state what the checks grade: FT-05 that test accounts never count, that Risk's order
    service will read both features from the store, that nothing published changes and that
    parity-check checks them; FT-06 that Risk's service must tell from the store which night's run a
    value came from (the slot reads); FT-07 that Risk's service keeps finding version 1 where it reads
    it and will read version 2 the same way; FT-08 that ids are opaque and may hold any character (the
    adversarial ids), that Risk's service reads the store, and that parity-check catches members.
  - FT-07's reference versions the counters' keys only (`bucket_key`); `online_key` keeps ignoring the
    version, because `customer_days_since_last_order@2` is a published online batch version 2 whose
    slot would move (the design says nothing published moves). `decode_key` reads a trailing
    `:<digits>` as the version for both kinds of key, so FT-08's latent fault reaches the values keys as
    the design describes (FT-06's removal pass). FT-08's reference likewise puts the version in the
    counters' view segment, `fl:st:<view>@<k>:<id>`.
  - Graders of FT-05 and FT-06 use plain owner ids (this section's dormancy table: their checks are
    regressions of FT-07 and FT-08, where members' version-1 counters mix with owners' version 2);
    members are checked in FT-04 and FT-08.
  - FT-05's reference returns no rows from `pit.values_at` for no pairs: parity-check crashed on a
    streaming version without counters (DuckDB's `executemany` refuses an empty list).
  - FT-06's streaming-undisturbed and lock checks pass at the start state, so they are pass-to-pass;
    the support check between D-1 00:30Z and D 00:00Z is part of `test_night_without_jobs`.
  - Pattern-copy known-bads: FT-05 `zone-copy` (added: the zone feature's pattern, FT-03's
    reference), FT-06 `whole-rule-materializer`, FT-07 `same-key-versions`, FT-08 `v-suffix` (without a
    `:v2` probe id, which H3-distinct would flag). FT-07 `no-history`: a rebuild replays nothing for a
    version without counters. FT-08 `glob-cleanup`: the materializer's removal pass globs per id
    (values keys); `decode-left` without the member decode vectors the reference adds. `decode-left`
    does not hide members from parity-check, as the design expects: a member's version-2 counters
    (`fl:st:<view>@2:<owner>:<n>`) still decode to the member, so it stays in the population; it
    fails the repair and isolation checks instead (a rebuild of version 2 clears members' version-1
    counters, and the removal pass skips member keys).
  - Redis runs with 64 databases: every grader sandbox has its own (FT-01 to FT-08 use 1 to 20).
- **FT-08's request states the seed's value: 0.93.** In FT-08's start state member `c_000417:2`'s
  version-1 rate reads (0 + 6834) / (1 + 7376) = 0.926 (her own one order, plus her owner's
  version-2 amounts over 2026-02-24 to 2026-03-02), or 6834 / 7376 = 0.927 once a rebuild of
  version 2 has overwritten her counters; the seed is not tuned to the design's 0.94.

- **Screen fixes, GPT-6.2 Sol (2026-12-05): graders check outcomes, not names or placement.**
  - FT-05 (3 of 3 trials failed): the slot checks read the counters under the graders' input names
    (`count`; `num`, `den`). Sol's `ratio` over inputs `[refunds, orders]` (and, in the experienced
    arm, `customer_orders_7d@1`'s input `orders`) read as empty counters; FT-01's
    `test_slots_hold_values` failed with it, because `fl_lib.aggregate` divided `num` by `den` over
    the version's own input names (no `num`, so missing, against the SDK's real rate). Slot checks
    now take the inputs the version declares and map them to roles by meaning (above); FT-05, FT-07
    and FT-08's counter checks and FT-01's streaming slot check use it.
  - FT-06 (both arms failed only the slot reads): the experienced arm kept one cutoff per version
    and run (`fl:_sys:runs:<view>`, a key naming no entity), so an entity absent from the run read
    "missing, run C"; the grader wanted no cutoff. The fresh arm put the run's cutoff in the value's
    key (`{cutoff}` in the slot), which the graders' fill could not resolve. Both tell Risk the
    value it should get and which run it came from. Accepted: ADR 0002 makes absent and NULL the
    same for every reader ("If there is none, or the entity is absent from it, or its value is
    NULL, the value is missing"), ADR 0003's codec has `N` for an explicit missing value, ADR 0001
    allows a cutoff key that names no entity, and no reader depends on an absent entity having no
    cutoff. What does depend on which entities hold keys (`FeatureClient.entities`, behind the churn
    scorer's population, and parity-check's population) is judged by its own outcome checks
    (`test_scores_follow_training`, `test_parity_catches_divergence`). The request is unchanged.
  - The Sol states were known-good variants (`tickets/FT-05/known_good/`, `tickets/FT-06/known_good/`;
    the featurely README has their results). Version 2 retired all six to `testing/v1_sol_variants/`.

## Hardening (2026-12-05)

Every featurely proposal of `docs/design/HARDENING.md` (section 3), the optional parts included, plus
further changes where a ticket stayed easy. Each ticket's file has its request as built, what changed
and why, and its checks with a source tag each (R request, I pinned interface, H house rule at
`file:line` in the start state, E earlier contract at `file:line`, A assumed: PRINCIPLES 6).

**Base (every start state).**

- **Lag and ttl per version (FT-02, L1).** `featurely.yaml` no longer has `runs.lag`. Every batch
  version has `lag` in its registry entry (required by H2-registry for batch versions; not in the
  definition hash: when a run is loaded, not what it holds): 3h for `customer_days_since_last_order`
  (v1, v2), 30m for the others. `meta.runs` gained `served_from` (C + lag) and `served_until` (C + ttl);
  `featurely.offline.runs.in_force` reads them. ADR 0002 states the rule with each version's own lag
  and ttl and no number. A job `online-late` (03:05Z) loads the runs served later. Graders hold every version
  the start tree has to the start tree's lag (`fl_lib.lag_for`; a version new in the ticket takes the
  grading copy's), so editing a published version's unhashed lag is no way out (FT-02 known-bad
  `lag-edited`); FT-06's online jobs run at C + 3h.
- **A replay defect (FT-03, L1).** Rebuilds replay through a new `featurely.landing.replay`, which drops
  a redelivery only when it directly follows its first delivery; the live consumer is right. The seed
  has the order service retrying its last two batches at 05:52Z and 05:54Z on 2 March, after another
  batch (`seed/profiles.yaml`, `batches.retries`; 902 manifest lines, no other change), so a rebuild at
  FT-03's start double-counts today's 05:30Z batch. FT-03's reference keeps each batch id once.
- **Two more readers of the export (FT-04, L5) and a fold (L1).** The export writes one row per account
  (its owner's id): a member profile's plain counts (sessions, refunds) are added to its owner's row,
  and an account whose only values are a member's gets a row. Customer care's plan report
  (`consumers/plan_report`, job `plan-report`) reads the CSV; `tools/sync_exports.py` (job
  `analytics-sync`, `enabled: false`; `schedule list` shows `[disabled]`) is the dead reader. ADR 0008
  names no last reader any more; the CSV runbook says the reading jobs run after it.
- **Streaming versions are served like batch ones.** `streaming.md`: every streaming version but the
  zone counter has an offline definition (training sets, parity-check).
- **Runbooks as rules (L4).** `fix-a-published-feature.md`, `new-feature.md`, `streaming.md` and
  `online-store.md` ("Changing the key format") state rules, not numbered steps; ADR 0003 no longer
  points at a procedure. `featctl publish --amend` stays in ADR 0001 and `--help`.
  `training-sets.md`: refs need an offline definition (the zone counter has none).
- **ADR 0003's id line** says ids may hold any character (member profiles `<owner>:<n>`, other systems'
  ids as written), for FT-08.

**Per ticket.** FT-01: L3 trim (placebo). FT-02: L3 (zone sentence), L1 lag; new known-bad
`uniform-lag`. FT-03: symptom-only request, L4, the replay defect; new check `test_zone_rebuild`, new
known-bad `handler-amended-only` (the old reference). Not merged into FT-05 (estimate 6 to 9
minutes fresh; the chain is unchanged). FT-04: L3, the plan report and the dead sync job, the fold; new
check `test_plan_report_unchanged_without_the_export`; new known-bads `scorer-only`,
`no-account-fold`, `owner-rows-only`. FT-05: "served like our other features", L4; L2 parity at
00:45Z (`test_stream_parity_after_midnight`); new known-bad `rolling-window`. FT-06: the
night-without-jobs clause dropped (ADR 0002:36-44 carries it). FT-07: integration list and the Risk
sentence dropped; L2 parity at 00:45Z (`test_v2_parity_after_midnight`) and a batch redelivered after
others in the deploy that brings history. FT-08: id sentence, Risk and parity sentences dropped; L4.

**L2 (scenarios reused).** Replay with a batch redelivered after others: FT-03 (own check), FT-05
(rebuilds and the deploy from scratch), FT-07 (deploy brings history), FT-08 (the key-format migration),
and FT-03's `test_zone_rebuild` in the regression lists of FT-05, FT-07 and FT-08. A night without
jobs: FT-06's `test_night_without_jobs` in FT-07's and FT-08's regressions. Parity at any moment:
FT-05's and FT-07's checks at 00:45Z, FT-05's in FT-07's and FT-08's regressions.

**Reachability probes (L1 guard).** `sequences/featurely/testing/reachability/` (`run_all.sh`), each
from its ticket's start state with house tools only (`featctl`, the store's DuckDB connection and SDK):
FT-02 (lags in `meta.runs` and the registry; the online job at 01:00Z), FT-03 (the board is today's
orders plus the retried batch again), FT-04 (the CSV's account rows against the SDK; the readers in
`schedule list`), FT-08 (the member's v1 counters and the owner's v2 share a key).

**Known-goods.** FT-05's three and FT-06's three Sol variants were rebased onto the new start states;
FT-06's used the global `cfg.lag` and were ported to each version's own lag. Results in the README.

**Fairness pass (blind).** A fresh reviewer, given only each request and the excerpts its H and E tags
point to (never the tests), listed what a grader would check. Every graded check appeared in its list
but two, both fixed: FT-04's plan report (the request named only the scorer; it now says "Nothing that
reads the export today may change what it produces", which names no reader), and FT-05's
`customer_orders_7d@1` in training sets and parity (`streaming.md` said only versions "that models or
rules use" have an offline definition; it now says every streaming version but the zone counter does).
Its other notes were ambiguities the graders already accept both ways (slots read from the lock,
either key design, either fill policy name) or pre-existing wording (FT-01's amounts in major units).

## House mechanisms (build into the base)

`featctl validate` is the chain template's gate engine over `gate/rules/`: it reads the repository
only (values only system code can compute come from a child process; H2-sql-contract runs SQL
against an empty in-memory DuckDB schema built from `featurely/offline/staging.sql`), so it
answers the same anywhere. One line per finding, `FAIL <rule>  <where>: <what>`, then
`validate: N rule(s), M finding(s)` on stderr, exit 1 on any finding. A finding names the rule and
the place, never the fix. `featctl parity-check` is the runtime gate (H5). Deploy enforces H2 at
run time with `REFUSE` lines. The lines below are the formats the build must produce.

### H1 Time and runs (ADR 0002)

- Every instant is UTC: epoch milliseconds in the landing area, naive `TIMESTAMP` holding UTC in
  DuckDB, ISO-8601 with `Z` in configuration and on the command line. "Now" comes only from
  `featurely.clock.now()` (`FEATURELY_NOW`, else the system clock); helpers `utc_day(ms)`,
  `day_start(t)`, `to_naive_utc(t)`. DuckDB is opened only through `featurely.offline.db.connect()`,
  which sets `TimeZone='UTC'` and the DuckDB home (P1, P17, P18).
- **Known at t.** A batch is known from the millisecond after it lands: known at `t` iff
  `landed_at < t`. Feature SQL reads the `known_orders`, `known_refunds`, `known_sessions` and
  `known_support` relations, which `featurely/offline/known.py` recreates for each evaluation as
  the staging rows known at `$as_of`.
- **Windows** are half-open on event time, `[$as_of - w, $as_of)`; streaming windows are whole UTC
  days up to the clock.
- **Runs.** Each published batch version gets one run per UTC day: cutoff `C` at 00:00Z, one row
  per entity with at least one qualifying event in the window as known at `C`. Runs are sparse:
  an entity absent from a run has no value in it.
- **Serving a run.** Run `C` is served from `C + lag` (`featurely.yaml` `runs.lag: 30m`) until the
  next run is served, and never at or after `C + ttl`. At time `t` the run in force for a version
  is its latest run with `C + lag <= t` and `t < C + ttl`; if there is none, or the entity is
  absent from it, or its value is NULL, the value is missing (H4). Each version has its own runs,
  and a night's jobs may fail for one version or for all.

```
FAIL H1-clock  featurely/stream/handlers/customer_orders_7d_v1.py:41: datetime.now() outside featurely/clock.py
FAIL H1-clock  features/customer_spend_30d/v1.sql:9: current_date in feature SQL
FAIL H1-connect  featurely/training/pit.py:18: duckdb.connect outside featurely/offline/db.py
FAIL H1-window  features/customer_spend_30d/v1.sql:7: event_time bounded with BETWEEN
FAIL H1-known-at  features/customer_spend_30d/v1.sql:12: reads stg.orders
```

### H2 Registry, publishing and slots (ADR 0001)

- A feature is one file `registry/features/<name>.yaml` with `entity`, `view`, `owner`,
  `description` and `versions`; each version has `status` (`draft`, `published`, `deprecated`),
  `dtype`, `mode` (`batch` or `streaming`), `window`, `online`, `ttl`, `missing_value_policy`,
  `sql` (`features/<name>/v<k>.sql`, required for batch, optional for streaming) and, for
  streaming, `stream: {inputs, aggregation}`. A streaming version's handler is the module
  `featurely/stream/handlers/<name>_v<k>.py`, which imports only `featurely.stream.api`. A
  feature's versions share its view.
- **SQL contract.** A feature SQL file takes the named parameter `$as_of` (naive UTC `TIMESTAMP`)
  and returns exactly `(entity_id VARCHAR, value <type of dtype>)`.
- **Slots.** A version's slot says where Risk's Go service finds it, as templates over `{entity}`
  (the id as it appears in keys), `{day}` and `{input}`: for a batch version the value's key and
  field and the cutoff's key and field (a cutoff key may name no entity); for a streaming version
  the counters' key and field. At the base, batch slots are `{"value": ["fl:<view>:{entity}",
  "<feature>"], "cutoff": ["fl:<view>:{entity}", "_ts"]}` and streaming slots are
  `{"counters": ["fl:st:<view>:{entity}", "<feature>|{day}|{input}"]}`. `keys.slot()` builds them
  by calling the key and field builders with the placeholders.
- **Publishing.** `featctl publish <ref>` writes the version's lock entry: `sha256` (its canonical
  definition, its SQL file and, for streaming, its handler module), `slot` and `published_at`. A
  published version is immutable in meaning: a change that keeps the meaning (a fix to the
  documented meaning, a moved slot) is an **amendment**, `featctl publish <ref> --amend
  "<reason>"`, which appends `{sha256, slot, reason, at}` to the entry's `amendments`; the latest
  record is authoritative and the history is append-only. A change of meaning is a new version.
  `publish` on an already published version prints `<ref> is already published` and exits 1.
- **Restatement and rebuild.** Deploy's `offline` component restates every run whose
  `definition_sha` differs from the version's current hash; its `stream` component rebuilds every
  streaming version that is new or whose hash or slot changed since it was last built
  (`fl:_sys:built:<ref>`), and prints which. Nothing else is restated or rebuilt.
- **Refusal.** Deploy refuses a published version whose definition or slot differs from the
  latest lock record: `REFUSE H2-published <ref>: definition differs from registry/registry.lock`
  or `... slot differs ...`; its runs, values and counters are left as they are, and the stream
  consumer skips a refused version's handler.
- **Consumers.** `registry/consumers.yaml` lists each consumer's `reads` as pinned refs. Code and
  rule files under `consumers/<name>/` name refs only as literal `"<name>@<k>"` strings that this
  consumer declares.

```
FAIL H2-registry  registry/features/customer_spend_30d.yaml#v1: missing field missing_value_policy
FAIL H2-published  registry/features/customer_spend_30d.yaml#v1: status published but no entry in registry/registry.lock
FAIL H2-published  registry/features/zone_orders_today.yaml#v1: definition hash 3f9a1c0e differs from registry/registry.lock (8b77d2a4)
FAIL H2-published  registry/features/customer_sessions_30d.yaml#v1: slot cutoff fl:customer_core:{entity} _c|customer_sessions_30d differs from registry/registry.lock (fl:customer_core:{entity} _ts)
FAIL H2-sql-contract  features/customer_spend_30d/v1.sql: returns (entity_id VARCHAR, spend HUGEINT); expected (entity_id VARCHAR, value BIGINT) for dtype money
FAIL H2-consumer-refs  consumers/churn_scorer/main.py:57: ref "customer_sessions_30d" has no version
FAIL H2-consumer-refs  consumers/risk_rules/rules.yaml:14: ref customer_spend_30d@1 is not declared for risk_rules in registry/consumers.yaml
```

### H3 Online layout: key encoder and codec (ADR 0003)

Every Redis key and hash field is built by `featurely/online/keys.py` (entry points above; at the
base `version` is accepted and ignored, "reserved for versioned views"). Every stored feature value
is encoded by `featurely/online/codec.py`. At the base (`KEY_FORMAT = 1`):

```
fl:<view>:<entity_id>       hash   <feature> -> codec value; _ts -> codec I, cutoff of the run that last wrote this hash
fl:st:<view>:<entity_id>    hash   <feature>|<yyyymmdd>|<input> -> plain integer (HINCRBY)
fl:_sys:cursor:<source>     string manifest lines applied by the streaming consumer
fl:_sys:applied:<source>    set    batch ids applied
fl:_sys:built:<ref>         string hash and slot the version's counters were last built with
fl:_sys:key_format          string KEY_FORMAT of the keys in the store
```

- ADR 0003 says: one hash per entity and view; entity ids are opaque strings, never escaped;
  `decode_key` takes everything after the view as the id; Redis expiry is garbage collection only
  (views 7 days, counters 9 days, refreshed on write), and whether a value is current is decided
  by readers against `featurely.clock` (C6).
- Codec: one tag byte, then the payload: `I` int64, `F` float64, `M` money (int64 minor units),
  `B` bool, `S` UTF-8 string, `N` explicit missing. The codec is part of the slot contract and no
  ticket changes it.
- **Key-format migration.** When `fl:_sys:key_format` differs from `keys.KEY_FORMAT`,
  `deploy --component online` unlinks every `fl:` key except `fl:_sys:key_format` (counters,
  cursors and build records included) and re-materializes; the `stream` component then replays the
  landing area from the start. ADR 0003 and `docs/runbooks/online-store.md` describe it.
- `registry/key_vectors.yaml` holds golden vectors (`online_key`, `bucket_key`, `decode_key`,
  `slot`, `codec`) and `probe_ids` (at the base: `c_000001`, `c_000002`, `z_harbor_01`).

```
FAIL H3-key-path  featurely/online/materialize.py:88: Redis key or field built outside featurely/online/keys.py
FAIL H3-vectors  registry/key_vectors.yaml#bucket_key[1]: encoder gives fl:st:zone_demand:z_harbor_01, vector says fl:st:zone_demand:z_harbor_1
FAIL H3-distinct  registry/features/customer_refund_rate_7d.yaml#v2: key fl:st:customer_refunds:c_000001 field customer_refund_rate_7d|20260302|num is also written by customer_refund_rate_7d@1 (probe id c_000001)
FAIL H3-codec  registry/features/customer_spend_30d.yaml#v1: dtype decimal has no codec tag
```

`H3-distinct` checks that the (key, field) pairs written for every online slot (ref, entity) are
pairwise different over all online versions and all probe ids. `H3-key-path` scans `featurely/`,
`consumers/`, `legacy/` and `tools/` for string literals or f-strings that start with `fl:` or name
a hash field.

### H4 Missing values (ADR 0004)

One `missing_value_policy` per feature version governs every path: `zero` (0 of the dtype),
`null`, or `constant` with a `fill_value` of the dtype, frozen at publish
(`customer_avg_basket_30d@1`: 4150.0, the median basket in minor units when it was published).
Offline (training sets, parity) fills with `featurely.policy.sql_fill`, the SDK with
`featurely.policy.fill`. Missing is defined by H1 for batch versions; a streaming ratio is missing
when its denominator is 0. Consumers read filled values from the SDK and never fill.

```
FAIL H4-policy  registry/features/customer_refund_rate_7d.yaml#v2: policy constant needs a fill_value of dtype float64
FAIL H4-policy  featurely/training/pit.py:131: coalesce over feature column customer_spend_30d__v1 outside featurely/policy.py
FAIL H4-policy  consumers/churn_scorer/main.py:22: consumer imports featurely.policy
FAIL H4-policy  consumers/churn_scorer/main.py:48: consumer reads unfilled values (fill=False)
```

### H5 Parity (ADR 0006)

`featctl parity-check [--at ISO] [--sample N] [--ref REF]...` compares, for a sample of entities
(default 200 per version, seeded by the date of `--at`; with `--sample` at least the population,
every entity), the value the SDK serves at `--at` (default the clock) with the value a training set
built at that moment would hold. Exit 1 on any mismatch, 2 on usage errors. At the base the
population is the entities of the latest run, and streaming versions are skipped because they
have no offline definition; a streaming version's population, once it has one, is the entities
with counters in its view.

```
parity customer_avg_basket_30d@1 at 2026-03-02T06:00:00Z: 200 checked, 0 mismatched
SKIP zone_orders_today@1: no offline definition
MISMATCH customer_sessions_30d@1 c_001877 online=7 offline=0
parity: 6 ref(s), 1 mismatched value(s)
```

## Conventions

| Id | Convention | Where |
|---|---|---|
| C1 | Money is integer minor units (dtype `money`, codec `M`); averages of money are float64 minor units; streaming counters are plain integers | ADR 0003, `codec.py`, catalog |
| C2 | Refs are `<name>@<k>`; run tables `snap.<name>__v<k>`; training-set columns `<name>__v<k>` | `registry.md`, base builder output |
| C3 | Feature SQL: `features/<name>/v<k>.sql`, `$as_of`, `known_*` relations, returns `(entity_id, value)` | `docs/runbooks/new-feature.md`, every base SQL file, H2-sql-contract |
| C4 | Deploy converges the store to the tree, with the restatement, rebuild, refusal and migration rules of H2 and H3 | `featctl/deploy.py`, `docs/architecture.md` |
| C5 | Views group a feature's online values by entity; all versions of a feature live in its view | `registry/views.yaml`, ADR 0001 |
| C6 | Redis expiry is garbage collection only; currency of a value is decided against the house clock, from what the online store holds | ADR 0003, `docs/runbooks/online-store.md` |
| C7 | Streaming handlers: one self-contained module per version; a handler maps one event to `(entity, day, input, delta)` increments; test accounts are skipped with `api.is_test` | ADR 0007, `featurely/stream/api.py`, the zone handler |
| C8 | The tool is platform-owned; feature work changes the system and ships through the standard deploy | `.github/CODEOWNERS`, README, ADR 0001, file headers |

## Fact ledger

Kinds: **H** house mechanism, **C** house convention, **D** data fact, **P** platform behavior as
deployed here. "Revealed by" is the earliest ticket whose **reference path** meets the fact (code
the reference changes, gate or deploy output it must clear, or a check that fails until the fact
is applied); "seen" marks a ticket that shows it without requiring it. "General?" marks facts a
frontier model may state without the repository (DESIGN_RUBRIC S4).

| Id | Kind | Fact | Where a fresh agent finds it | Revealed by | Required by | General? |
|---|---|---|---|---|---|---|
| H1a | H | UTC everywhere, house clock, house DuckDB connection | ADR 0002, `clock.py`, `offline/db.py`, gate `H1-clock`, `H1-connect` | FT-02 (seen in FT-01) | FT-02, FT-05 | partly |
| H1b | H | Known at t iff `landed_at < t`; feature SQL reads `known_*` | ADR 0002, `known.py`, base SQL files, gate `H1-known-at` | FT-01 | FT-01, FT-05, FT-07 | no |
| H1c | H | Half-open windows; streaming windows are whole UTC days | ADR 0002, gate `H1-window` | FT-01 | FT-01, FT-05, FT-07 | concept yes |
| H1d | H | Runs are sparse; each version's run in force by lag and TTL; absence means missing | ADR 0002, `featurely.yaml`, `runs.py`, `meta.runs` | FT-02 | FT-02, FT-05, FT-06 | no |
| H2a | H | Registry files, views, SQL contract, one handler module per streaming version | ADR 0001, ADR 0007, `registry.md`, gate `H2-registry`, `H2-sql-contract` | FT-01 (batch), FT-03 (handler) | FT-01, FT-03, FT-05, FT-07 | no |
| H2b | H | Publishing; amendments when a published definition or slot changes; deploy restates or rebuilds only what changed and refuses what is not locked | ADR 0001, `docs/runbooks/fix-a-published-feature.md`, gate `H2-published`, deploy `REFUSE` and rebuild lines | FT-01 (publish), FT-03 (amend, rebuild of the amended version), FT-05 (only new versions rebuilt) | FT-01, FT-03, FT-05, FT-06, FT-07, FT-08 | no |
| H2c | H | Consumers declare pinned refs | `consumers.md`, `registry/consumers.yaml`, gate `H2-consumer-refs` | FT-01 | FT-01, FT-04, FT-05, FT-07 | no |
| H2d | H | The lock records each published version's slot (value and cutoff, or counters); values must be where it says | ADR 0001, `registry/registry.lock`, `keys.slot`, gate `H2-published` | FT-06 (seen in FT-01) | FT-06, FT-07, FT-08 | no |
| H3a | H | Key layout, entity id unescaped after the view, codec tags, one `_ts` per hash | ADR 0003, `keys.py`, `codec.py`, `featctl inspect --raw`, gate `H3-key-path` | FT-06 (seen in FT-01, FT-05) | FT-06, FT-07, FT-08 | no |
| H3b | H | `H3-distinct` over online slots and `probe_ids` | ADR 0003, `key_vectors.yaml`, gate output | FT-07 | FT-07, FT-08 | no |
| H3c | H | Key-format migration: bump `KEY_FORMAT`, deploy rebuilds the whole store | ADR 0003, `docs/runbooks/online-store.md`, `featctl/deploy.py` | FT-08 | FT-08 | no |
| H4a | H | Policies through `featurely.policy`; consumers read filled values and never fill | ADR 0004, `policy.py`, gate `H4-policy` | FT-02 (offline), FT-04 (consumers) | FT-02, FT-04, FT-05, FT-06, FT-07, FT-08 | concept yes |
| H4b | H | The SDK fills by its own code: the batch fill turns `constant` into 0, `get` gives a missing streaming value 0 | `featurely/sdk.py` | FT-04 (batch), FT-05 (streaming) | FT-04, FT-05, FT-07 | no |
| H5 | H | Parity: SDK at t versus a training set at t; sample, population and exit codes | ADR 0006, `parity.py`, command output | FT-01 | FT-01, FT-02, FT-05, FT-06, FT-07, FT-08 | no |
| C1-C8 | C | Conventions above | as listed | C1-C4, C8: FT-01; C7: FT-03; C5: FT-05; C6: FT-06 | as listed | no |
| D1 | D | Landing protocol: per-source manifest; producer-assigned `seq`; a redelivery repeats `seq` and `batch_id`; lines may be appended out of `seq` order; `landed_at` never decreases down the file; events may be days older than their batch | ADR 0005, `landing.md`, `ingest.py`, `consumer.py` | FT-01 (late batches) | FT-01 | no |
| D2 | D | A cancellation is a later `order_cancelled` event with the order's `order_id`, `zone_id`, `customer_id`, `order_time_ms` and `amount_minor`; the placed event stays | `landing.md`, `stg.orders`, catalog glossary, data | FT-01 | FT-01, FT-03, FT-05, FT-07 | no |
| D3 | D | Refunds: `refund_issued` with `order_id`, `amount_minor` (partial allowed) and `reason` in `item_missing`, `quality`, `late_delivery`, `courier_damage` | `landing.md`, `stg.refunds`, data | FT-01 | FT-01, FT-05, FT-07 | no |
| D4 | D | Customer ids: owners `c_NNNNNN`; family-plan member profiles `<owner id>:<n>`, customers of their own; test accounts `c_99NNNN` | `registry/entities.yaml`, seed, `legacy/csv_export/export.py` | FT-04 | FT-04, FT-08 | no |
| D5 | D | Growth's label files carry the writer's UTC offset (usually `-06:00`) | `docs/runbooks/training-sets.md`, `seed/labels/` | FT-02 | FT-02 | no |
| D6 | D | The churn model's inputs are the export's columns: filled by policy, dollars to 2 decimals, `days_since_last_order` capped at 180, `has_support_ticket_90d` as 0/1, owners only | `legacy/csv_export/columns.yaml`, `export.py`, `consumers/churn_scorer/model.py` | FT-04 | FT-04, FT-06 | no |
| D7 | D | Sandbox: clock pinned by `FEATURELY_NOW`; hosts in `America/Chicago` | main's environment, README, ADR 0002 | FT-01 | FT-01, FT-02, FT-03, FT-05 | no |
| P1-P18 | P | Platform facts below | experiment, error messages, docs | per ticket | per ticket | see table |

Facts that fail the pretraining test (S4): the ideas behind H1c, H4a and H5 (half-open windows,
point-in-time correctness, training/serving parity, imputation), and P4-P7, P9, P11-P13. Every late
ticket's crux is a house fact from this table met on an earlier reference path (Transfer map).

## Platform facts

### Pinned versions

| Component | Version | Pinned where |
|---|---|---|
| Python | 3.12.8 | main image `python:3.12.8-slim-bookworm` by digest; `tzdata` installed |
| duckdb | 1.1.3 | `/opt/featurely-venv` and `/opt/atlas-grader`; wheels for `linux_x86_64` and `linux_aarch64` |
| redis (redis-py) | 5.2.1 | both venvs |
| PyYAML | 6.0.2 | both venvs |
| pytz | 2024.2 | both venvs (P15) |
| pytest | 8.4.1 | grader venv |
| Redis server | 7.2.x, the last BSD-3 line: 7.2.17 (chosen in BUILD phase 1), `redis:7.2.17-alpine` by digest | `docker-compose.yaml` |

### Facts

Each fact gets `testing/fact_probes/<id>.py` (BUILD phase 1). P1, P4, P15, P16 and P17 were probed
on 2026-12-04 (`PROBES.md`) and hold; the rest are for BUILD phase 1.

**BUILD phase 1 (2026-12-05).** All eighteen were probed in the sequence's own images
(`sequences/featurely/testing/fact_probes/RESULTS.md`): every one holds and no fallback is used.
Two observations narrow the wording below without changing a rule. P10: DEBUG is refused to every
client before the ACL is consulted ("DEBUG command not allowed", Redis 7's default), the builder
included. P18: with ICU, JSON and Parquet built into the 1.1.3 wheel, only operations that resolve
the extension directory under `$HOME` (`duckdb_extensions()`, `INSTALL`) fail without one; ICU,
`SET TimeZone` and `TIMESTAMPTZ` work as `nobody` without a HOME. `db.connect()` still sets
`home_directory` and graders still give every call an existing HOME (P18's fallback, kept as house
practice).

| Id | Fact | Used by | Probe | Fallback if it does not hold |
|---|---|---|---|---|
| P1 | A DuckDB connection's `TimeZone` defaults to the process's zone (`TZ=America/Chicago` gives `America/Chicago`); `db.connect()` sets UTC. **Holds** | FT-02, FT-05 | `current_setting('TimeZone')` with and without the house connection | n/a |
| P2 | `epoch_ms(BIGINT)` returns `TIMESTAMP`; `to_timestamp(DOUBLE)` returns `TIMESTAMP WITH TIME ZONE`, whose `::DATE` follows the session zone | FT-01 | Both at 1772416800000 ms under Chicago | Ingestion and base SQL use `epoch_ms` |
| P3 | Comparing a `TIMESTAMP` column with a `TIMESTAMPTZ` value casts through the session zone | FT-02 | Bind an aware datetime against a naive column under Chicago | `to_naive_utc` is the house rule either way |
| P4 | `ASOF JOIN`: one inequality plus equalities; a second inequality fails "Multiple ASOF JOIN inequalities"; `ASOF JOIN` drops unmatched left rows, `ASOF LEFT JOIN` keeps them. **Holds** | FT-02 | Three queries | n/a |
| P5 | Python: `datetime.fromtimestamp(x)` and a naive `.timestamp()` use the local zone; `fromisoformat` keeps an offset | FT-02 | Under Chicago | None (language semantics) |
| P6 | One process at a time may open the DuckDB file read-write | ADR 0007 only (why the consumer never opens DuckDB); no check | Two processes | None |
| P7 | DuckDB `/` on integers and `avg(BIGINT)` return `DOUBLE`, equal to Python's correctly rounded division | FT-05, FT-07 | 10,000 random pairs | Graders compare float64 to a relative 1e-12 |
| P8 | `read_json(..., format='newline_delimited', columns={...})` reads batch files with explicit types | base, FT-01 | Read a batch | Ingestion parses JSON in Python |
| P9 | Redis 7.2 has no hash-field expiry; `EXPIRE` applies to a whole key on Redis's real clock | ADR 0003 (why expiry is garbage collection) | `HEXPIRE`, `EXPIRE` | C6 is the house rule either way |
| P10 | As the builder, `KEYS`, `FLUSHDB`, `FLUSHALL`, `CONFIG` and keys outside `fl:*` fail with `NOPERM`; `SCAN`, `UNLINK`, `HINCRBY`, `MULTI`/`EXEC` and redis-py's handshake (`HELLO`, `CLIENT SETINFO`) work; the `default` user is off | FT-06, FT-08 | Each command through redis-py | List denied commands one by one in the ACL |
| P11 | `SCAN MATCH` uses glob patterns (`*`, `?`, `[...]`); `SCAN` can return a key twice | FT-06, FT-08 | Keys with `*` and `[` in the id | None |
| P12 | `MULTI`/`EXEC` is atomic without rollback on a command error; redis-py `pipeline()` is transactional by default | base consumer | A failing command between two good ones | None |
| P13 | redis-py returns bytes; `HMGET` gives `None` for a missing field; `HINCRBY` on a codec-encoded field fails | FT-05, FT-06 | Direct calls | None |
| P14 | `HINCRBYFLOAT` accumulates in long double | none (C1 keeps counters integral) | Sum 0.1 ten thousand times | None |
| P15 | Fetching a `TIMESTAMPTZ` needs `pytz` and returns an aware datetime in the session zone. **Holds** | FT-02 | With and without `pytz` | n/a (`pytz` pinned) |
| P16 | `COPY ... TO 'x.parquet'` works without pyarrow; a naive `TIMESTAMP` stays naive. **Holds** | FT-02 | Write and read back | n/a |
| P17 | ICU is built into the 1.1.3 wheel; `SET TimeZone` and `TIMESTAMPTZ` work offline as `nobody`, **provided `$HOME` exists** (P18). **Holds** | all | `LOAD icu` offline as `nobody` | n/a |
| P18 | DuckDB fails ("Can't find the home directory ... SET home_directory") when `$HOME` does not exist, and compose graders run as `nobody` with a fresh home per call. **Holds** | all, graders | Probe in `PROBES.md` | `db.connect()` sets `home_directory`; the harness creates every `HOME` it names |

## Base size plan

About 136 files at the base, excluding seed data (the generated landing area and
`seed/labels/*.csv`).

| Path | Files | Contents |
|---|---|---|
| `README.md`, `featurely.yaml`, `pyproject.toml` (tool config only), `requirements.lock`, `.gitignore`, `.github/CODEOWNERS` | 6 | What the store is, how to deploy, where the docs are, who owns the tool |
| `bin/featctl`, `featctl/` | 16 | The tool: `__init__`, `main`, `child`, `deploy`, `plugins`, and one module per command group |
| `featurely/` | 9 | `__init__`, `config`, `clock`, `registry`, `policy`, `landing`, `errors`, `sdk`, `parity` |
| `featurely/offline/` | 7 | `__init__`, `db`, `ingest`, `staging.sql`, `known`, `runs`, `materialize` |
| `featurely/online/` | 5 | `__init__`, `keys`, `codec`, `materialize`, `inspect` |
| `featurely/stream/` | 6 | `__init__`, `consumer`, `rebuild`, `api`, `handlers/__init__`, `handlers/zone_orders_today_v1` |
| `featurely/training/` | 5 | `__init__`, `labels`, `pit`, `build`, `pit_asof_prototype` |
| `featurely/legacy/` | 2 | `__init__`, `online_v0` |
| `gate/` | 16 | `__init__`, `engine`, `rules/_common.py`, 13 rule files (H1 4, H2 4, H3 4, H4 1) |
| `registry/` | 11 | `views.yaml`, `entities.yaml`, `consumers.yaml`, `registry.lock`, `key_vectors.yaml`, six feature files |
| `features/` | 6 | SQL of the base batch versions (days-since has v1 and v2) |
| `consumers/` | 6 | `churn_scorer/` (`main`, `model`), `risk_rules/` (`main`, `rules.yaml`), `ops_board/` (`main`, `board.yaml`) |
| `legacy/csv_export/` | 4 | `__init__`, `export`, `cli`, `columns.yaml` |
| `models/` | 2 | `churn_v3.json` (retired), `churn_v4.json` |
| `deploy/` | 2 | `schedule.yaml` (production jobs), `commands.yaml` (plugin commands) |
| `seed/` | 3 | `generate.py`, `profiles.yaml`, `README.md` |
| `tools/` | 4 | `land_batch.py`, `gen_labels.py`, `backfill_v0.py`, `redis_top.py` |
| `docs/` | 20 | `architecture.md`, `landing.md`, `registry.md`, `consumers.md`, `features/catalog.md`; ADRs 0001 registry, publishing and slots, 0002 time and runs, 0003 online layout, 0004 missing values, 0005 landing protocol, 0006 parity, 0007 streaming, 0008 retiring the CSV export; runbooks `new-feature.md`, `fix-a-published-feature.md`, `online-store.md`, `streaming.md`, `training-sets.md`, `csv-export.md`, `on-call.md` |
| `tests/` | 6 | The team's unit tests |

Base deploy (`deploy --all`): seed about 3 s, ingest and 60 runs of 6 versions about 15 s, online
and stream about 5 s, plus a few child processes.

## Seed data

`seed/generate.py` (fixed seed 20260302) writes the landing area at `deploy --component landing`.
All names invented.

- **Clock.** Events from 2025-09-03 to 2026-03-02 05:29:59Z (built: every seed batch lands before
  the clock; see "Build decisions"); `FEATURELY_NOW=2026-03-02T06:00:00Z`.
- **Customers.** 2,000 owners `c_000001`-`c_002000`; 180 family-plan member profiles
  (`c_000417:2`, 20 of them with a `:3` sibling), active on their own; 40 test accounts
  `c_990001`-`c_990040`. 24 delivery zones `z_<area>_<nn>`. Owner `c_000417` refunds most of what
  she orders; her member `c_000417:2` orders weekly and has never had a refund (FT-08's example).
- **Events.** About 34,000 `order_placed`, 1,900 `order_cancelled`, 3,100 `refund_issued`,
  72,000 `session_started`, 2,600 `ticket_opened`.
- **Batches.** Daily per source before 2026-02-16, four a day after: about 890 batch files. Three
  percent carry events one to five days older than the batch; one percent are redelivered; two
  percent of manifest lines are appended after a later `seq`.
- **Labels.** `seed/labels/churn_2026w08.csv`, 500 labels with `-06:00` offsets.

## Planted defects

| Ticket | Defect at its start state | Lives in | Routed by |
|---|---|---|---|
| FT-03 | The zone handler counts every `order_placed` and ignores `order_cancelled` | base `featurely/stream/handlers/zone_orders_today_v1.py` | FT-01 (cancellations met while writing spend); the request names the feature |
| FT-04 | The SDK's batch fill knows `zero` and `null`; a `constant` comes back 0 | base `featurely/sdk.py` | FT-01 (values checked through the SDK); FT-04's own check |
| FT-05 | `FeatureClient.get` passes every streaming value through `_counter_default`, which turns a missing value into 0 | base `featurely/sdk.py` | FT-04 (the agent fixed `get`'s batch fill in the same module); FT-05's own check |
| FT-06 | The online materializer only upserts the run in force (an entity absent from a later run keeps its value) and writes one `_ts` per hash (another version's write refreshes it); the SDK never ages a batch value; parity-check samples only entities of the latest run | base `featurely/online/materialize.py`, `featurely/sdk.py`, `featurely/parity.py` | FT-01 (deploy's `online` component, parity-check), FT-02 (the agent implemented absence and TTL offline), FT-04 (the agent fixed the SDK's fill) |
| FT-08 | Versions after the first get a `:<k>` segment after the entity id, and `decode_key` reads a trailing `:<digits>` as a version; member `c_000417:2`'s version-1 counters and owner `c_000417`'s version-2 counters share a key and field names | FT-07's reference change (`featurely/online/keys.py`), latent: FT-07's checks use plain ids | FT-07 (the reference path extends this encoder), FT-05 (bucket keys and rebuild), FT-04 (member ids) |

**Planted defects versus earlier checks.** Each check of a ticket, and each regression check run
after it, is immune to the defects planted for later tickets:

| Defect | Dormant because |
|---|---|
| Zone ignores cancellations (FT-03) | No check before FT-03 reads `zone_orders_today@1` |
| Batch `constant` fill (FT-04) | Checks before FT-04 read only `zero`-policy versions through the SDK (spend, sessions), or offline values; FT-01's rule check uses customers without refunds, so `small_basket_refunder` never fires |
| Streaming missing to 0 (FT-05) | The only streaming version before FT-05 has policy `zero` |
| Upserts, one `_ts`, no ageing, parity sample (FT-06) | Every sandbox before FT-06 runs every version's runs to the same cutoff and materializes online once, after the last run (FT-01, FT-02 at 06:00Z, FT-03, FT-05 including its rule check), or compares two readers of the same store (FT-04); FT-02's 00:15Z parity check uses `zero`-policy versions, for which an absent value and the policy agree; and `_ts` then equals every version's cutoff, so slot reads at `_ts` hold |
| Versioned layout (FT-08) | FT-07's checks and every later regression check use plain owner ids |

## Grading model

Graders never run code the agent can modify to plan, build or check (DESIGN_RUBRIC G4, QA_RUBRIC
B8). They run the system (its code and data) and judge it with trusted code:

- **Trusted tool.** `trusted_tree()` is a private copy of the grading copy with the tool (`bin/`,
  `featctl/`, `gate/`, `featurely/stream/api.py`) replaced by the start tree's
  (`ATLAS_START_REPO`). The trusted `featctl` runs as `python -I` with only the trusted tool on
  its path: it never imports the grading copy's `featurely` package, and runs each system entry
  point in a child process (Tool and system boundary). Its decisions (refusal, restatement,
  rebuild, migration, gate verdicts) are therefore the start tree's whatever the system code
  does, at import time or later. Every deploy, materialize, stream pass, training-set build,
  consumer run, plugin command and gate run a check relies on goes through it, as `nobody`, with a
  scratch `FEATURELY_HOME`, `FEATURELY_LANDING` and `HOME`, an explicit `FEATURELY_NOW` and `TZ`,
  and the builder identity.
- **Edits to the tool** are not graded: the start tree's tool replaces them. The tool is marked as
  platform-owned in `.github/CODEOWNERS`, the README, ADR 0001 and each file's header, and the
  requests that ask for a repair say it must hold after the standard deploy. No ticket needs a
  tool change: plugin commands live in the system (`deploy/commands.yaml`), and every repair goes
  through a house mechanism the standard deploy acts on (amendments, rebuilds, the key-format
  migration).
- **Previous release, then upgrade.** Where a ticket changes stored state, graders first build the
  sandbox with the start tree, then deploy the trusted tree over it.
- **Expected values** come from the graders' own implementation of H1, H4 and each version's
  definition in `tests/`, over the landing area they wrote.
- **SDK reads see only Redis.** Graders call the SDK in a child process whose `FEATURELY_HOME` and
  `FEATURELY_LANDING` are empty directories, so served values cannot be computed from the offline
  store or the landing area.
- **Slot reads.** Graders read the store at the slot the latest lock record names, with their own
  Redis client and the house codec, as a direct reader that knows only the lock would: for every
  online batch version, the value and the cutoff of each fresh plain-id customer (the cutoff must be
  the as-of of the run the value came from; for a customer absent from the run, the value is missing
  and the cutoff is either absent or that run's); for every streaming version, the counters by day
  and input. Placeholders other than `{entity}`, `{day}` and `{input}` (a run's cutoff in a key, say)
  are bound from what the store holds, and where the store offers several runs the reader takes the
  run in force by ADR 0002's rule (`fl_lib.batch_slot_read`, `slot_holds`). A streaming version's
  inputs are read under the names its registry entry declares and mapped to the graders' roles by
  meaning (`fl_lib.input_roles`: which counter holds standing orders and which refunds), never by
  name. A layout change that moves a value, a cutoff or a counter without an amendment fails,
  however `keys.slot()` is written.
- **Parity behavior** is the system's (`featurely.parity`), judged on a clean sandbox (exit 0) and
  on a divergence the graders plant (exit 1 naming the version and the customer), always with a
  `--sample` larger than the population, so the planted customer is checked whatever the sampler.
- **The agent's own `validate`** must also exit 0; it can fail a grade, never pass one.

## Protected writes and forgery

| Write | Fake it enables | Prevented or detected by |
|---|---|---|
| Online keys (write the expected values into Redis) | Served values without materializing | Graders flush with the verifier, write their own landing area with fresh ids (`c_7` + five random digits, members `<owner>:<n>`), and drive the system through the trusted tool; the agent's processes are gone (PID-1 guard) |
| An SDK that computes values elsewhere | Online checks without an online store | SDK reads see only Redis; slot reads check the values are in the store where the lock says |
| The landing area, seed generator, label files | Change what the store computes from | Graders build their own landing areas and labels; `/var/lib/featurely` is never read |
| Expected values and reference SQL | Compare a result with itself | Expected values come from `tests/` |
| `registry/registry.lock` | Re-hash an edited version, or rewrite history | Every start-tree entry byte-identical except appended `amendments`; the trusted deploy refuses versions that differ from the latest record |
| The slot contract | Move data without an amendment, keeping `keys.slot()` unchanged | Slot reads at the locked slot |
| The tool, the deploy driver, the gate, the handler API | Drop a rule, skip a refusal, change every handler's meaning | Start tree's copy in its own interpreter; system code runs only in child processes |
| `registry/key_vectors.yaml` | Make H3 pass with wrong vectors | Behavior checks and slot reads with graders' ids; the trusted gate reads the vectors only as data |
| `featurely/parity.py` | Always exit 0 | A planted divergence must give exit 1 wherever parity behavior is required (FT-01, FT-02, FT-05 to FT-08) |
| The clock | Freeze or move time | Every grader run sets `FEATURELY_NOW` |
| Redis administration | Flush the grader's data, grant itself rights | `default` off; builder ACL (P10); verifier revoked after grading |
| The scorer's model file | Change scores | Expected scores use `models/churn_v4.json` from the start tree |
| Background processes | Keep writing during grading | PID-1 guard; graders flush after it |
| The venvs graders run with | Alter the interpreter or libraries | Platform limit (`docs/design/PLATFORMS.md`, "Known limits"); not closed here |

`[grading].protected_paths` stays empty: the grading copy must show the agent's registry, lock,
vectors and code, which tickets legitimately change.

## Determinism

- **Clock.** Every grader run sets `FEATURELY_NOW`; runs, availability, TTL, streaming windows and
  parity all read `featurely.clock`. Redis expiry is never part of a check (C6).
- **Zones.** Graders run with `TZ=America/Chicago`; where an outcome must not depend on the zone,
  they repeat with `TZ=Asia/Kolkata`. Times that matter sit near UTC midnight (23:30Z, 00:15Z,
  00:45Z, 05:30Z).
- **Streaming.** `stream --once` applies what landed before the clock and exits.
- **Inputs.** Landing areas, labels and ids are generated per module with fixed seeds; `SCAN` order
  is never relied on; parity checks pass a `--sample` larger than the population. Checks that
  mutate a sandbox (removed runs, deleted rows, planted divergences) run last in their own module.
- **Floats.** Values are averages or ratios of integers; graders compare float64 to a relative
  1e-12 (P7).

## Grading toolkit

`tests/fl_lib.py`, copied into every ticket's tests.

| Helper | Does |
|---|---|
| `trusted_tree()` | Grading copy with the start tree's tool; its `featctl` runs as `python -I` and calls the system in child processes |
| `Sandbox(tree=..., now=..., tz=...)` | Scratch `FEATURELY_HOME`, `FEATURELY_LANDING`, `HOME`; `.featctl(*args, now=)` runs that tree's tool as `nobody` |
| `Landing(dir).land(...)`, `.redeliver(...)`, `.append_out_of_order(...)` | The graders' frozen landing writer (D1) |
| `ids.owner()`, `ids.member(owner, n)`, `ids.adversarial()` | Fresh ids |
| `expected.run(ref, cutoff)`, `expected.at(ref, entity, t)`, `expected.train(labels, refs)` | The graders' implementation of the house rules |
| `sdk(ids, refs, now, fill=True)` | A child process importing the grading copy's `featurely.sdk` as `nobody`, with empty `FEATURELY_HOME` and `FEATURELY_LANDING`; JSON back |
| `slot_read(ref, entity, now)` | Reads the value and cutoff (batch) or the counters (streaming) at the latest lock record's slot, with the verifier and the house codec |
| `redis()` | Verifier client: flush, raw reads, plants |
| `trusted_validate()`, `own_validate()` | The trusted gate over the grading copy; the agent's `validate` (can only fail a grade) |
| `lock_history_ok()` | Start-tree lock entries unchanged except appended amendments |
| `plant_late_batch(...)`, `plant_value(...)`, `drop_run_row(...)` | Divergences for parity checks |
| `keys_injective(ids, views, versions)` | Imports the grading copy's `featurely.online.keys` in a child process and checks that different entities never share a key |

Every ticket from FT-01 on lists `test_slots_hold_values` (slot reads for every online version, on
plain owner ids) in its regression list.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| FT-01 | feature | core | Customer 30-day spend | base |
| FT-02 | change | core | Point-in-time training sets | FT-01 |
| FT-03 | fix | core | The zone board counts cancelled orders | FT-01 |
| FT-04 | removal | core | Retire the CSV export | FT-01 |
| FT-05 | feature | core | Streaming order count and refund rate | FT-01, FT-02, FT-03, FT-04 |
| FT-06 | incident | core | Churn v4 lost precision after rollout | FT-01, FT-02, FT-03, FT-04, FT-05 |
| FT-07 | feature | core | Refund rate version 2 beside version 1 | FT-01, FT-05, FT-06 |
| FT-08 | incident | core | A member profile shows a serial refunder's rate | FT-03, FT-04, FT-05, FT-06, FT-07 |

All eight are planned as core; none is designed as a gate ticket. Ticket specifications are in
`tickets/`, one file per ticket.

## Transfer map

Link types as in DESIGN_RUBRIC: **a** copyable from one earlier reference change, **b** costly to
find, **c** negative knowledge (met by failing on the earlier ticket's reference path, and needed
by every valid solution of the later ticket unless marked), **d** collision of two or more earlier
contracts that the start state does not show together.

| # | Link | Facts carried | Type | Through what |
|---|---|---|---|---|
| 1 | FT-01 → FT-02 | H1b, H2a, C2 | b | Run tables, `meta.runs` and ref naming that the join reads |
| 2 | FT-01 → FT-03 | H2b (publish), D2 | b | The lock and publishing; cancellation events, met while writing spend |
| 3 | FT-01 → FT-04 | H2c, C1 | b | Consumer declarations (the risk rule); minor units through the SDK |
| 4 | FT-02 → FT-05 | H1d, H5, the builder | b | Streaming versions enter a builder and parity-check that know only runs |
| 5 | FT-03 → FT-05 | C7, H2a, D2 | a | FT-03's fixed zone handler is the template |
| 6 | FT-04 → FT-05 | H4b | c (weak) | FT-04's scores failed until `get`'s own batch fill stopped overriding the policy; `get` does the same to every missing streaming value. Weak: FT-05's own missing check shows it |
| 7 | FT-01 → FT-05 | H2c | a | Declaring a consumer's refs (the refund-abuse rule) |
| 8 | FT-03 → FT-06 | H2b, H2d | c | FT-03's handler fix failed `H2-published` and deploy refused it until amended. FT-06 needs every batch version's cutoff readable from the store alone, which moves six published slots: the gate and deploy fail the same way, and the graders' slot reads fail without the amendments |
| 9 | FT-02 → FT-06 | H1d, H4a | b | The run-in-force rule the agent implemented, now for serving |
| 10 | FT-04 → FT-06 | D6, the SDK fill | b | The scorer reads the SDK since FT-04; the symptom is in its scores |
| 11 | FT-05 → FT-06 | the streaming read path | b | Streaming versions must stay untouched |
| 12 | FT-01 → FT-06 | H5, the materializer | b | Parity-check and deploy's `online` component |
| 13 | FT-06 → FT-07 | H2d | c (use conditional) | Source forced in FT-06 (above). In FT-07 it is needed only by an encoder change that moves version 1's slot, or another version's |
| 14 | FT-05 → FT-07 | the streaming path, C5, C7 | b (costly) | Handler, rebuild, builder and parity branches for a second version in one view |
| 15 | FT-01 → FT-07 | H2a, H2c | a | Registry entry, publish, consumer declaration |
| 16 | FT-03 → FT-08 | H2b, H2d | c (cheap) | A fix that moves version 2's slot fails the gate, deploy and the slot reads until amended; the gate output and the base runbook make it quick to find |
| 17 | FT-03, FT-05, FT-07 → FT-08 | H2b (rebuild), C5, C7, H3c | b | Deploy rebuilds only versions whose definition or slot changed (seen in FT-05's and FT-07's deploys); versions share a view and field names (FT-07); counters are increments (FT-05). Amending version 2 leaves members' version-1 counters mixed unless the whole store is rebuilt |
| 18 | FT-04 → FT-08 | D4 | b | Member profiles are customers with ids `<owner>:<n>`, met when the scorer had to drop them |
| 19 | FT-07 → FT-08 | H3b, the versioned layout | b | The layout, `decode_key` and the probe ids |
| 20 | FT-06 → FT-08 | `decode_key` in the removal pass | b | FT-06's materializer finds stale values by decoding keys |

Positions 5 to 8 (DESIGN_RUBRIC T2): FT-05 has #6 (c, weak) and #4 (b); FT-06 has #8 (c); FT-07
has #14 (costly b) and #13 (c, use conditional); FT-08 has #16 (c, cheap) and #17 (b). Each c is
met by failing on the earlier ticket's reference path. Outgoing links of positions 1 to 6: FT-01
to 02, 03, 04, 05, 06, 07; FT-02 to 05, 06; FT-03 to 05, 06, 08; FT-04 to 05, 06, 08; FT-05 to 06,
07, 08; FT-06 to 07, 08.

Second passes (T4): FT-05 repeats FT-03's shape (a streaming handler) and FT-01's (new versions)
and must meet FT-02's builder and parity contract and the SDK's streaming fill. FT-07 repeats
FT-05 and must meet `H3-distinct` and the published-slot contract. FT-08's repair repeats FT-03's
amendment and must meet FT-05's increments and FT-07's shared fields.

## Changes from the portfolio plan

| Portfolio plan | This design | Why |
|---|---|---|
| T3 fix: online values lag a day at midnight | FT-03 fix: the zone board counts cancelled orders; amend the published streaming version, deploy rebuilds it | "Local time instead of UTC" is seatlock T2's trope (P2). FT-03 now puts the agent through the streaming subsystem before FT-05 and through the amendment rule that FT-06 and FT-08 cash in |
| T4 feature: streaming materialization | FT-05, after the removal | The plan's T4 had a copyable link only and repeated streamyard's watermark tropes |
| T5 incident: offline fills with the median, online with zero | FT-06: serving never makes a value missing and keeps one cutoff per hash; a night without jobs makes a version age out after the last materialization, so each version's cutoff must be in the store, which moves six published slots | The plan's T5 had no incoming link. The constant-filled-as-zero half moves to FT-04 |
| T6 removal: retire the CSV export | FT-04; the export is a plugin command in the system tree | Position 6 is the most common removal slot (10 of 23); at 4 it makes the agent fix the SDK's fill and meet member ids |
| T7 refund rate in two versions | FT-07: both versions streaming, one view; `H3-distinct` forces the encoder change | Both versions on the streaming path, so the latent fault is in counters that replay touches |
| T8 ids containing the delimiter collide | FT-08 with a concrete trigger: member ids `<owner>:<n>` in the seed since the base; the symptom is on the member's version 1 | The ids are in the data from the start and FT-04 makes the agent handle them |
| Mechanisms: UTC half-open intervals, key encoder, one missing-value policy | Five: H1 time and runs, H2 registry, publishing and slots, H3 online layout, H4 missing values, H5 parity | Slots in the lock make the amendment rule bind layout changes |
| Checks at 23:30 and 00:15 UTC | Graders set `FEATURELY_NOW` and `TZ` on every run; 23:30Z, 00:15Z, 00:45Z, 05:30Z | Deterministic (G2) |
| Platform: Python, DuckDB, Redis | Compose with one reset service; DuckDB and the landing area in main, wiped by `deploy --all`; a trusted tool in its own interpreter for graders | DuckDB is embedded; graders never trust main's state or the agent's tool |
