# streamyard growth log

One entry per stream, in build order (`GROWTH-PLAN.md`).

## Stream 1: Platform package tests (2026-12-07)

**Built** (all new files; no existing file edited): `environment/repo` grew from **368,799 to
548,356** characters (+179,557, the plan's measure).

| Piece | Files | Chars |
|---|---|---|
| Runner tests (`pkg/consume/run_test.go`, `errors_test.go`) | 2 | 25k |
| Bootstrap tests (`pkg/consume/bootstrap_test.go`) | 1 | 12k |
| TxSink tests, `-tags integration` (`pkg/consume/txsink_integration_test.go`) | 1 | 13k |
| `consumetest` extension: `recorder.go` (a recording handler), `cluster.go` (topics with configs, watermarks, seeding a group, group state, delete-records), `letters.go` (dead-letter writer and reader), `rebalance.go` (members, `Rebalance`, which the package doc named but did not have) | 4 | 17k |
| Codec: wire format, per-writer resolution, outage vs decode errors, strict walk incl. sized blocks and a randomized prefix/extension check (`codec_test.go`, `strict_test.go`, `testdata/`) | 2 + 6 | 30k |
| Dead letters: Send, envelope v1/v2 Parse, `deploy/dlq.yaml` (`dlq_test.go`) | 1 | 12k |
| Registry: client against a fake Confluent API, check-schemas, check-schemas `--reader`, lock and fingerprints (`fake_test.go`, `registry_test.go`, `local_test.go`) | 3 | 34k |
| Ledger: loading, kinds, phases, Pending's refusals (`ledger_test.go`, `testdata/release`) | 1 + 8 | 14k |
| Money, topics and namespaces, kafkax identity, metrics (`*_test.go`, `topics/testdata/catalog`) | 4 + 2 | 23k |

Not covered on purpose: `pkg/eventtime` and `pkg/stores` (SX-07 and SX-06 change them; the plan
says not to pin them), `pkg/codec/orders.go` (SX-01 and SX-04 change it), `pkg/pg`.

**Checks.**
- `go test ./...` (main, uncached): **11.0 s** at the base and at every gold's end state (10.6 s of
  it is `pkg/consume`); `-count=5` of `./pkg/...` stable. In the workstation (devstack `gs1`, the
  issued credentials in the environment) 11.0 s, green.
- `go vet ./...` and `go vet -tags integration ./pkg/...` clean; gofmt clean; `go.mod`/`go.sum`
  unchanged (tests run with `-mod=readonly`).
- TxSink integration tests: green at all nine states against a throwaway Postgres 17.12 (`PGHOST`
  etc.; each test makes its own schema with the `sink_offsets` migration and drops it).
- Deploy at the base (devstack `state SX-01`): reset 5.24 s, deploy 3.4-3.6 s. `streamctl verify`:
  `sy-gate: ok (13 rules, 86 Go files, 30 migrations)` at the base; also ok at SX-05's and SX-08's
  end states (gold deployed), with `go test ./...` green there in the workstation.
- **Golds: all eight apply** in order (gold loop), with `go build`, `go vet`, `go test ./...` and the
  integration tests green at the base and after each.
- Forbidden-string scan (the plan's list, broadened): no hit in any new file. The production
  generator's literals were compared with the new files' tokens: no generator fact appears (shared
  tokens are generic words, base topic/group/schema names and the plan's example stores). One
  generic field name in the strict-walk schema was renamed to stay clear of a WMS field.

**Interlocks planted** (tests an agent runs after changing the runner or TxSink; all must pass at
each gold's end state, and do):
- `pkg/consume/run_test.go:83` commit after the handler; `:110` and `:140` transient handler errors
  retried in place, holding only their partition; `:165`, `:215`, `:237` permanent errors
  dead-lettered with envelope v2 (or holding the partition without a writer, or with an unknown
  reason); `:259` no commit past a record whose letter is not acknowledged; `:304`, `:331`, `:369`
  stop, revoke and revoke grace; `:495` namespaces. Checked against SX-05's known-bads (on SX-01..04):
  `commit-before-dlq-ack` fails `:237` and `:259`; the others pass (their defects are production
  facts, as designed).
- `pkg/consume/bootstrap_test.go:134-373`: partition order, commit only after the full read, records
  past the watermarks to the live consumer once, skip when offsets exist, compacted log, log start.
- `pkg/consume/txsink_integration_test.go:161-352`: `sink_offsets` round trip, rows and offsets in
  one transaction, restart at the sink's offsets over Kafka's, a partition without a row starting at
  the group's offsets (ADR 0002, deviation 11), batch rollback, savepoint per dead letter, stop
  mid-batch, namespaced keys. These are what SX-07's and SX-08's TxSink sinks rely on; the default
  `go test` skips them (build tag).
- `pkg/codec/codec_test.go:286-353`: resolution failures cached per writer, outages not cached and
  not decode errors, trailing and short bodies refused (`ErrUndecodable`).
- Repository invariants that every end state keeps: `pkg/registry/local_test.go`
  (`TestTheRepositorysLockIsCurrent`), `pkg/ledger/ledger_test.go` (`TestTheRepositorysLedgerLoads`),
  `pkg/dlq/dlq_test.go` (every `dlq: true` service registered), `pkg/topics/topics_test.go` (every
  consumed topic declared, none retired).

**Base bugs found (recorded, not fixed).**
1. `consumetest.Cluster.Fast` sets a 50 ms commit interval for a zero `CommitInterval`; franz-go
   refuses anything under 100 ms (`autocommit interval 50ms is less than allowed 100ms`), so
   `consumetest.Start` with a config that leaves it zero never consumes. The new tests set 100 ms.
2. `money.ParseDecimal` accepts a bare sign (`"+"`, `"-"` parse as 0), a doubled sign (`"--5"` as
   500) and a sign inside the fraction (`"1.-5"` as 95). Tests cover only well-formed input.
3. `consume.Bootstrap`'s `readTo` returns only when it sees offset `end-1`; a partition whose last
   offset is never delivered (a compacted-away record, a transaction marker) would read forever.
   Not reachable with the base's producers; not tested.

**Left undone.** No `pkg/eventtime`/`pkg/stores` tests (by the rules above). `pkg/pg` has no test.

**Hand-off.**
- Use `consumetest` for any consumer test: `NewRecorder`, `DLQ`/`Letters`, `Seed`, `StartMember`,
  `WaitState`. Always set `CommitInterval` (100 ms) on configs given to `Start` (bug 1).
- Tests that read the environment must survive a workstation: there `SY_CREDENTIALS` names a file
  with `KAFKA_BROKERS`, and kafkax reads it once per process, so "variable unset" assertions fail
  there (one was removed for that reason). Set what you need with `t.Setenv`.
- Metrics are process-wide: compare deltas.
- Box 4 has `~/gs1/goldloop.sh` (gold loop plus `go build/vet/test` and the integration tests at each
  state, in a `golang:1.26.10` container on the `sx-go` caches) and `~/gs1/kbcheck.sh` (pkg tests
  against SX-05's known-bads). The loop expects a Postgres in `sx-go`'s network namespace:
  `docker run -d --rm --name gs1-pg --network container:sx-go -e POSTGRES_USER=gs1
  -e POSTGRES_PASSWORD=gs1 -e POSTGRES_DB=gs1 postgres:17.12-alpine`.
- My first rsync to the box used `--delete` on `sequences/streamyard/` (build/ excluded); later
  ones did not. If the box held files under that path that the Mac does not, they are gone.
- Devstack `gs1` and the Postgres container are down.

## Stream 2: Service tests and fixtures (2026-12-07)

**Built** (all new files; no existing file edited): `environment/repo` grew from **548,356 to
788,906** characters (+240,550, the plan's measure). That is over the row's 150k: every file is a
test of existing behaviour or a fixture with a test, but streams 3-6 should aim at the low end
(about 140k each) to land near 1.35 M, inside the band.

| Piece | Files | Chars |
|---|---|---|
| Orders: `FromDecoded` (channels, delivery speed, device, lines, provenance, row JSON); integration: `Validate`'s refusals, upsert/get/cancel, idempotent landing, a cancellation that stays, `ByStore`/`BySKU`, the fixture orders against `db/seed/dev.sql` | 3 | 25.6k |
| Payments: validation, `Handle`'s permanent/transient split (invalid, short body, outage, every writer version v1-v4), invalid payments dead-lettered under the runner per `deploy/services.yaml`; integration: latest status by event time, late older events, idempotence | 2 | 16.1k |
| Audit: sy-audit's topics from `deploy/dlq.yaml`, non-letters skipped; integration: v2 and v1 letters indexed, idempotent by position, logical names in a namespace, `List` filters/order, `reindex-dead-letters` | 2 | 14.8k |
| Finance export (integration): sections and columns (orders' sixth column not pinned: SX-01 changes it), store-local day cut incl. the 25-hour October day, UTC refunds, daily section, run row and checksum, re-runs, determinism; `Dir`; `cmd/sy-finance-export` totals line | 3 | 16.5k |
| Verifysink: every spec whole (topic declared, a service consumes it in its group, projector registered, query takes `$1`), `Text`, payments/refunds projectors; integration: missing/differ report and summary line, stop at committed offsets, `--from/--to`, orders spec with the directory | 2 | 18.4k |
| Deploy: repository migrations vs `migrations.sum`, `db sum` a no-op, name/number refusals, components order; integration (Postgres + kfake): migrate, sum mismatch, edited applied migration, rollback, pre-phase before migrations, ops order/once/refusals, live kinds (topic.config, group.seek earliest/offsets, group.delete, topic.delete, pause/resume), seek refused with members, topics create/align/refusals (repartition, other team's topic, undeclared, retired without pending delete, retired DLQ) | 2 | 29.2k |
| Sandbox naming (`sbxN`, `sy_sbx_N`, `Env`, `Apply`, `IsNamespaced`) and the copy of topics (offsets, keys, headers, timestamps, own configs, tombstones) and group offsets on kfake | 1 | 7.9k |
| API: `limit`, `timeParam`, `dayParam`, error bodies, read-only routes; integration: every base resource and its errors | 2 | 20.3k |
| streamctl: help and exit codes, `--repo`, usage errors, `verify` exit code, `db sum`; `toAvro`; `produce` (refusals, fixture into a sandbox, key); `inspect-dlq`, `dlq redrive`; `topics`, `groups`, `schemas`; `inspect` (decode, undecodable kinds, filters, from-group/time, scan); fixtures contract. Harness `helpers_test.go` (kfake + read-only registry) | 7 | 63.0k |
| Codegen (generated packages current, latest version, stale package removed, Go per Avro construct), ops registry (every `go` step's op registered), procs (every service has its cmd), refunds `FromAvro` | 4 | 16.0k |
| `dev/fixtures/` (orders v4/v2, payments v4/v1, refunds v3, README) | 8 | 13.0k |

**Checks.**
- `go test ./...` (main, uncached, `golang:1.26.10` on the `sx-go` caches): **11.2-12.0 s** at the
  base and at every gold's end state; in the workstation (devstack `gs2`, issued credentials) 12 s,
  green. `go vet ./...` and `go vet -tags integration ./...` clean; gofmt clean; no new module.
- Integration tests (`go test -tags integration ./internal/... ./pkg/consume/`, Postgres 17.12
  `gs2-pg`): green at all nine states. Each test builds a fresh schema from `db/migrations` in order
  (so each end state's migrations are what it tests against) and drops it.
- Deploy at the base (devstack `state SX-01`): reset 5.24 s, deploy 3.5 s. `streamctl verify`:
  `sy-gate: ok (13 rules, 114 Go files, 30 migrations)` (test files are outside the gate's rules).
- **Golds: all eight apply** in order (`~/gs2/goldloop.sh`), with build, vet, `go test ./...` and
  the integration tests green at the base and after each.
- The fixtures README flow was run for real in a devstack sandbox (create, dev seed, deploy,
  `up --only`, produce all six order/payment files, inspect-dlq, curl): payments end as the README
  says. Sandbox dropped.
- Forbidden-string scan (the plan's list, broadened to `cut short`, `wall clock`, `reuse`, store ids
  as any number): clean. The production generator's literals and numbers were compared with the new
  files' tokens: shared tokens are schema field names, enum symbols, base topic/group names, zone
  names and the plan's example stores. Renamed on the way, to stay clear: a test schema's `weight`
  field, a `loyalty` subject, an Amsterdam test store, fake registry ids in the 300s (now 500s), a
  JSON test value shaped like a kiosk message, `orders.json`/`store-daily` in tool tests.

**Interlocks planted** (tests an agent meets when changing these; all pass at each gold's end state):
- `internal/orders/mapping_test.go:45-253`: the row mapping of fields every writer has; nothing about
  coupons/promotions (SX-01) or the JSON path (SX-04). `store_integration_test.go:119` `Validate`.
- `internal/verifysink/specs_internal_test.go:55`: a new spec (SX-03, SX-06) must name a declared
  topic, a consuming group and a registered projector.
- `internal/ops/ops_test.go:51`: every `go` ops step (SX-04, SX-08) names a registered operation.
- `internal/procs/procs_test.go:38`: every service of `deploy/services.yaml` has `cmd/<name>/main.go`.
- `internal/codegen/codegen_test.go:46`: `gen/avro` is what `streamctl gen` writes from `schemas/`.
- `internal/deploy/migrations_test.go:38`: migrations numbered without gaps and matching their sum.
- `internal/finance/export_integration_test.go:197-412`: the export file's sections, the day cuts,
  the run row; SX-01's column and SX-08's re-export keep it whole.
- `internal/payments/sink_test.go:244`, `internal/audit/indexer_integration_test.go:127-284`: letters
  as sy-audit and the API read them, both envelopes.
- `internal/streamctl/dlq_test.go`, `cluster_test.go`, `inspect_test.go`: output of `inspect-dlq`,
  `dlq redrive`, `groups lag/describe/list`, `topics`, `schemas`, `inspect` as graders and runbooks
  read it (stream 3: a change to these lines fails here by design).

**Base bugs found (recorded, not fixed).**
1. `deploy --component migrate` on an empty database fails before its first migration: `Migrate`
   reads `ops_applied` (made by migration 0008) to find pending pre-phase steps first. Every
   environment starts from the restored dump, so it is not reached; the tests start from a
   migrated schema.
2. `streamctl produce --partition N` is ignored: the producer uses `StickyKeyPartitioner`, which
   never reads `Record.Partition` (checked: `--partition 1` wrote to the key's partition 4). Not tested.
3. `inspect` and `inspect-dlq` of a topic that does not exist fail with kafkax's raw
   `end offsets of X/-1: UNKNOWN_TOPIC_OR_PARTITION`; their own "no topic"/"no dead-letter topic"
   messages are unreachable. Tests assert only exit 1 and the topic's name.
4. `sy-finance-export` prints only EUR and GBP in its summary line (`totals`); a third currency is
   in the run row but not printed.

**Left undone.** No tests of `internal/daily`, `internal/kiosk`, `cmd/sy-kiosk-json` or the orders
sink's `Handle` (SX-04 and SX-08 change or remove them; `NewOrderDecoder`'s signature changes at
SX-04). `streamctl replay`, `ops list`, `stores`/`warehouses`, `finance export` and `sandbox
create/drop` need Postgres and a live cluster together; not covered beyond their usage errors.

**Hand-off.**
- Integration tests use one pattern: `newTestDB` (per package, since no shared test package is in
  these rows) makes a schema from `deploy.LoadMigrations`, skips without `PGHOST`/`PGDATABASE`, and
  never calls `pg.Open` (which would read `SY_CREDENTIALS` once per process and leak the workstation's
  identity into kfake tests). Run with `~/gs2/t.sh -- "go test -tags integration ./internal/..."`
  on box 4 (Postgres `gs2-pg` on 5433 in `sx-go`'s namespace; start it as stream 1's note says, `-p 5433`).
- Stream 3: `internal/streamctl/helpers_test.go` gives `newSCEnv` (kfake + `scRegistry`, a read-only
  Confluent API) and `scRun`; new commands can be tested the same way. Test helpers there are
  prefixed `sc`; avoid those names.
- Stream 4: `internal/api/api_integration_test.go` has a filled world (`newAPITest`) to extend for new
  endpoints; internal helpers in package `api` are prefixed `apiTest`. The list cap test
  (`params_internal_test.go:22`) pins ADR 0010's 1000.
- Fixture ids are `DEV-O/P/R-400xx`, not the plan's `O-4xxxx`: the fixtures are produced into
  sandboxes, which copy the restored database, and that range overlaps ids already there. Prose and
  test examples that never land in a sandbox can keep `O-4xxxx`.
- Box 4: `~/gs2/goldloop.sh` (this stream's loop, integration tests included), `~/gs2/t.sh`.
  Devstack `gs2` and `gs2-pg` are down.

## Stream 3: streamctl (2026-12-07)

**Built** (all new files; no existing file edited): `environment/repo` grew from **788,906 to
940,975** characters (+152,069: code 103.9k, tests 28.9k, runbook 18.7k). A little over the
140k aim; streams 4-6 have about 410k left to land at 1.35 M.

| Piece | Files | Chars |
|---|---|---|
| Subcommand extension (`extend`: adds `schemas diff`, `topics show`, `groups report`, `dlq stats` without touching `cluster.go`/`dlq.go`; dispatch on the first positional argument, help line extended, every other path unchanged) and shell completion (`completion bash\|zsh`, words from topics.yaml, services, dlq.yaml, schemas/, verify-sink specs) | `completion.go` | 11.0k |
| `lag` (per service group: lag, partitions behind, oldest unread broker time, backlog span; `--all`; `--watch D` rates/ETA/not-moving partitions; `--wait D [--max N]` exit 0/1, a bounded wait for scripts) and the shared position reader (committed offset, `sink_offsets` row, log start/end, member) | `lag.go` | 17.5k |
| `groups report [GROUP...] [--all] [--topic] [--json]` (per partition: committed, sink offset, log start, end, lag, member, last-read and newest broker times, behind, commit metadata) | `groups_report.go` | 5.4k |
| `topics show TOPIC [--all-configs]` (declaration in topics.yaml/dlq.yaml, cleanup in words, configs with source and declared value, drift, partitions with replicas/ISR/size/first-last broker times, groups with offsets) | `topics_describe.go` | 13.8k |
| `schemas diff SUBJECT \| FROM TO` (SUBJECT[@N], id:N, FILE.avsc; per named type: fields, types, defaults, docs, aliases/renames, enum symbols/defaults, fixed size; backward/forward resolution verdicts with hamba's `Compatible`; namespace-aware) | `schemas_diff.go` | 14.3k |
| `dlq stats [GROUP...] [--by reason\|origin\|consumer\|day\|error]` (counts, envelopes, first/last dead_at, indexed in `dead_letters` vs on the topic) | `dlq_stats.go` | 6.8k |
| `doctor [--only AREA,...] [--verbose]` (repo files agree, gate, stale/missing binaries; identity; brokers, declared/retired/undeclared topics, sandboxes; registry read-only lock check; migrations applied with checksums, ledger pending/refused, paused services; processes, log tail counts, strays) | `doctor.go` | 18.0k |
| `finance-status [--day \| --from --to] [--runs] [--check]` (runs per day, latest run's counts, file present and checksum) | `finance_status.go` | 5.3k |
| `internal/procs`: run-directory layout read back (`Instances`, `Strays`, `Binaries`, `NewestSource`), JSON log tail (`ScanLog`, `ParseLogLine`), dependency probes (`ProbeKafka/Registry/Postgres`, `Probes`) | `instances.go`, `logscan.go`, `probe.go` | 11.4k |
| Tests (kfake + the read-only test registry; temp trees) | `tools_test.go`, `reports_test.go`, `procs/instances_test.go` | 28.9k |
| Reference runbook: running streamctl, exit codes, every command by area, each new command's output explained | `docs/runbooks/streamctl.md` | 18.7k |

**Checks.**
- `go test ./...` (main, uncached, `golang:1.26.10` on `sx-go` caches): **11.3-12.5 s** at the
  base and at every gold's end state (`~/gs3/goldloop.sh`); new packages' tests about 2 s.
  `go vet ./...` clean, gofmt clean, no new module.
- Deploy at the base (devstack `gs3`, `state SX-01`): reset 5.24 s, deploy 3.4-3.7 s.
  `streamctl verify`: `sy-gate: ok (13 rules, 128 Go files, 30 migrations)`.
- `bin/streamctl help` lists `completion`, `doctor`, `finance-status`, `lag` and the four added
  subcommands. Each new command run once at the base on devstack: all exit 0, 8-62 ms each.
  Also exercised with `sy-orders` and `sy-payments` running (`doctor --only processes --verbose`,
  `groups report`, `lag --watch`), then `down`.
- Reachability probes (`testing/reachability/run.sh`, devstack `gs3`): SX-02..SX-08 all reachable,
  0 s each. Existing commands and their output untouched (stream 2's tests of them pass).
- **Golds: all eight apply** in order on the final tree, with build, vet and `go test ./...` green
  at the base and after each.
- Forbidden-string scan (plan list, broadened to `stock code`, `kiosk`, `firmware`, `local time`,
  `wall clock`, store ids as any number, Nov 2026 dates): clean. Generator literals and numbers
  compared with the new files' tokens: shared ones are base topic/group/table/column names, Avro
  config keys and the plan's example store; one test topic named like a production schema
  namespace was renamed (`prices.latest`).

**Leak judgments (for the integration pass).** No command prints a hard-coded fact; all read state.
Three views put existing facts on one screen that `groups describe`/psql already show: `lag`
(default, all service groups) shows the JSON sink's 311 left and its 17:40 stop, orders-sink's
stalled partition, and store-daily's last-read time; finance-status first showed per-day daily
gross (the doubled re-export days at a glance), so **totals were removed** from it (counts and file
state only). `doctor` names undeclared cluster topics (as `topics list` does). Nothing decodes
values; schemas diff shows only what `schemas show --versions` shows, as a diff.

**Interlocks planted.**
- `internal/streamctl/lag.go:53` (`Position`), `:190`, `:228`: lag/report position is the further
  of Kafka's commit and the `sink_offsets` row, so SX-07's and SX-08's TxSink sinks show in a
  `SINK` column (note when they differ). Depends only on the `sink_offsets` table, not on
  `pkg/consume` code the golds change.
- `internal/streamctl/completion.go:44` (`extend`), `:111` (`completions`);
  `tools_test.go:21` `TestEveryExtensionIsReachable`, `:66` `TestEveryCommandCompletes`: a new
  streamctl command or subcommand needs a completion entry; an extension file must sort after its
  command's file.
- `tools_test.go:317`: `procs.RunDir/LogDir` must agree with streamctl's `up`.
- `doctor.go:298-360`: declared topics/partitions, retired topics still live (SX-04's `topic.delete`),
  dead-letter registry vs services (SX-03/06/07 add groups), pending/refused ledger steps, strays
  (`procs.Strays`: sy-kiosk-json still running after SX-04 removes it).
- `schemas_diff.go:204`: the reader-vs-writer verdict an agent can run on SX-03/06 readers per
  writer version (same resolution as `check-schemas --reader`).

**Base bugs found (recorded, not fixed).**
1. `registry.CheckSchemas(..., register=false, ...)` (`streamctl check-schemas`) still calls
   `SetCompatibility` for a namespaced subject with no versions: the check writes to the registry in
   a sandbox. `doctor` does its own read-only comparison instead.
2. kafkax sets no client id, so every member is `kgo` in `groups describe`; instances cannot be
   told apart there. `groups report` shows the start of the member id instead.
3. (as stream 2's 3) `readLetters` on a missing dead-letter topic fails with kafkax's raw error;
   `dlq stats` checks the topic list first and says "no such topic".

**Left undone.** No `finance-status` test against Postgres (usage only); `doctor`'s cluster,
registry and database areas are exercised on devstack, not in `go test`.

**Hand-off.**
- New commands: `streamctl lag --wait` is the bounded way to wait for a consumer (runbooks,
  graders); stream 6 can cite `docs/runbooks/streamctl.md` and should keep generic examples.
- Stream 4: `finance-status` reads `finance_export_runs` only; it does not depend on the export
  file format. Stream 5: `pkg/dlq` stats / `pkg/registry` diff report could move logic out of
  `dlq_stats.go`/`schemas_diff.go`; `procs.Probes` and `procs.ScanLog` are there to reuse.
- Box 4: `~/gs3/goldloop.sh` (gold loop with build/vet/test, no integration), `~/gs3/t.sh`.
  Devstack `gs3` is down.

## Stream 4: Read API and finance (2026-12-07)

**Built** (new files, plus three small edits in owned paths): `environment/repo` grew from
**940,347 to 1,082,184** characters (+141,837, the plan's measure; the stream-3 figure 940,975
was measured with a stray file, the same `find` on the Mac gives 940,347). Code 78.7k, tests
51.0k, docs 11.8k.

| Piece | Files | Chars |
|---|---|---|
| Conditional GET: `s.read` registers a route with the same JSON and error bodies as `handle`, plus a weak ETag of the body, `If-None-Match` (weak comparison, lists, `*`) answered 304, a Cache-Control per route, errors `no-store` | `internal/api/etag.go` | 5.6k |
| Keyset cursors (`?cursor=`, `next_cursor`) on top of the unchanged `limit()` (ADR 0010's 100/1000), tied to list and a filter fingerprint (400 otherwise); time windows with a default span and a maximum | `pagination.go` | 7.1k |
| `GET /v1/orders` search (store, customer, sku, status, fulfilment, speed; 31 days, 400 with customer/sku) | `orders_search.go` | 5.0k |
| `GET /v1/refunds` (by `created_at`, paged), `GET /v1/refunds/{id}` (reason description, order summary or null) | `refunds.go` | 5.2k |
| `GET /v1/payments`, `/v1/payments/{id}` (other payments of the order), `/v1/payments/summary?by=status\|method\|scheme\|three_ds` | `payments.go` | 6.9k |
| `GET /v1/days/{day}` (every store open that local date, from `store_daily_totals`, per-currency totals) | `days.go` | 3.8k |
| `GET /v1/dead-letters/summary` (per group and reason, envelopes), `/v1/dead-letters/{topic}/{partition}/{offset}` (with letters of the same origin) | `deadletters.go` | 6.0k |
| `GET /readyz` (db within 2 s, directory, the tables the API reads), `GET /v1/status` (build, uptime, namespace, server version, newest migration, pool) | `health.go` | 5.0k |
| `GET /v1/finance/exports/{run}` (file present and agreeing with its row, latest of its day), `/{run}/file?section=` (rows as JSON, paged) | `finance_runs.go` | 4.3k |
| Route table, registered by one line in `New` (`server.go:38`, `s.routesExtra()`), outside every gold's hunk | `routes_extra.go` | 2.3k |
| Finance: export files read back header-driven (`ParseFile`, `SectionSpecs`), runs by id and by day (`RunByID`, `Runs` latest-only), `Check`/`CheckFile` (checksum, day, counts, per-section totals vs the run row), `Diff` of two files (keyed by id and occurrence), renderings `csv\|json\|jsonl\|summary`, `WriteDiff` | `internal/finance/{file,runs,check,diff,formats}.go` | 21.5k |
| `sy-finance-export --check [--day\|--from/--to\|--run]`, `--show N --format`, `--diff OLD,NEW [--max]`, `--dir`: read-only (no file, no run row); without them it exports exactly as before (`main.go`: one dispatch block) | `cmd/sy-finance-export/inspect.go` | 6.7k |
| Tests: cursors/refusals, fingerprints, windows, ETag matching, the read wrapper (304, errors uncached, 500s hide causes), `notReady`, path params, every extra route served by its own pattern and documented; integration: every new resource over stream 2's `newAPITest` world, a real `finance.Export` run and its file edited under it; finance offline (parse/refusals/totals/check/diff/formats) and integration (every run agrees with its file, runs by id/day vs `Latest`, two runs of a day diff); flag modes | 5 | 51.0k |
| `docs/api.md`: paging and conditional requests, readiness/status, each new resource, finance runs and the CLI modes (after the existing sections) | 1 | 11.8k |

**Checks.**
- `go test ./...` (main, uncached, `golang:1.26.10`): **11.3-11.9 s** at the base and every gold's
  end state; `go vet ./...` and `go vet -tags integration` of api/finance clean; gofmt clean; no new
  module. Integration tests of `internal/api`, `internal/finance` (Postgres `gs4-pg`): green at all
  nine states (`~/gs4/goldloop.sh`).
- Deploy at the base (devstack `gs4`, `state SX-01`): reset 5.24 s, deploy 2.6-3.5 s.
  `streamctl verify`: `sy-gate: ok (13 rules, 149 Go files, 30 migrations)`.
- Every endpoint curled on devstack at the base (production data): all 200, except
  `/v1/finance/exports/{run}/file`, 404 by design (production's export files are not in the image;
  the run then shows `present: false`). Cursor walk, foreign-filter cursor (400), over-long window
  (400) and `If-None-Match` (304) exercised there. `sy-finance-export --day`, `--check`, `--diff`,
  `--show --format summary|jsonl` and an edited file run on devstack.
- `devstack.py check --discard` (reference) on the final tree: SX-01, SX-03, SX-06, SX-07 all
  reward 1 (grade 26-75 s); the graders' API calls pass.
- **Golds: all eight apply** in order on the final tree.
- Forbidden-string scan (plan list, broadened: `kiosk`, `firmware`, `weight`, `shipment`, `local
  time`, `wall clock`, `doubled`, `truncated`, store ids 205/214/303, `41`, `277`, `412`, `608`,
  `611`, ticket amounts, warehouse cities, Nov 2026 dates) over every new file and the new doc
  sections: clean. Generator literals and numbers compared with the new files' tokens: shared ones
  are column/table names, enum symbols, base topic/group names, the plan's example stores and
  generic amounts; `304` is HTTP's Not Modified. Renamed on the way: a test letter offset 41, a test
  section named `shipments`, a doc example naming migration `0030_stores_kiosks.sql`.

**Leak judgments (for the integration pass).**
- **Dropped: an order timeline** (`/v1/orders/{id}/timeline`: placed, payments, refunds, sorted).
  Payments carry the true sale time and kiosk orders the kiosk's clock, so one call put an order's
  payment an hour before its placement: SX-07's crux on one screen. Removed before hand-off.
- No endpoint exposes `landed_at`, `updated_at`, `source`, `schema_id`, device or firmware; no
  fulfilment list read from `fulfilment_channels`. No multi-day totals series (stream 3's call on
  finance-status): `/v1/days/{day}` is one date; finance views compare a file with its own run only,
  never orders against daily totals, never recompute from tables.
- On one screen that the base already shows: `/v1/days/{day}` lists every store's stored total
  for a date (base: per store, `/v1/stores/{id}/days`); `/v1/finance/exports/{run}` and
  `--show --format summary` show one run's section totals (base: `/v1/finance/exports` and the
  exporter's own summary line). `/v1/refunds/{id}` returns the first row of a refund id (a doubled
  refund is not flagged; `/v1/refunds` lists both rows).

**Interlocks planted.**
- `internal/api/server.go:38` `s.routesExtra()`: SX-03/06/07's route hunks apply around it;
  `extra_internal_test.go:312` `TestNewRegistersEveryRoute` builds the server (net/http panics on
  a conflicting pattern) and checks each extra path is served by its own route at every end state;
  `:326` `TestExtraRoutesAreDocumented` (docs/api.md).
- `internal/finance/file.go:50` `SectionSpecs`: the export's sections and their id/amount/currency
  columns; `check_integration_test.go:22` every run agrees with its file (SX-01's column change and
  SX-08's re-export keep it), `:49` `Runs(latestOnly)` agrees with `Latest`, `:83` re-runs diff.
- `cmd/sy-finance-export/main.go:32` read-only dispatch: default export unchanged (SX-01's and
  SX-02's graders run the binary; both pass).
- New resources read `store_daily_totals`, `finance_export_runs`, `dead_letters`, `refunds`: SX-02,
  SX-08's repairs and new DLQs (SX-03-08) show through them without code changes.

**Base bugs and observations (recorded, not fixed).**
1. `pkg/money/money.go:73,90` doc comments use `"1912.40"` and `"GBP 5418.60"`, the SX-07 and SX-08
   ticket anchors (and stream 1's `money_test.go:95,130` repeats them). Not production-only facts
   (the tickets state them), but the integration pass may want neutral examples.
2. `sy-finance-export` logs `no entry in deploy/services.yaml` (WARN) on every run (`procs.Main`).
3. The export writes its run row before its file; a failed write leaves a row with an empty path.
   `CheckFile` reports it as "the run did not finish".

**Left undone.** No API `--format` for finance files (CLI only). The file view needs the files
in the export directory, which production does not have.

**Hand-off.**
- Stream 5/6: `docs/api.md` documents every route; a new route must be added to `extraRoutes` and
  the doc. New list endpoints: `pageParams` + `p.next` + `pageBody`; `window` for time windows;
  register with `s.read`.
- `finance.ParseFile/Check/Diff` are header-driven; a runbook (finance re-export) can cite
  `sy-finance-export --check` and `--diff`.
- Box 4: `~/gs4/goldloop.sh` (gold loop, build/vet/test plus api/finance integration),
  `~/gs4/t.sh` (Postgres `gs4-pg` on 5434). Devstack `gs4` and `gs4-pg` are down.

## Stream 5: Libraries and operations (2026-12-07)

**Built** (new files, plus comment lines in `deploy/env/streamyard.env`; no other existing file
edited): `environment/repo` grew from **1,082,184 to 1,230,640** characters (+148,456, the plan's
measure). Code 79.6k, tests 66.5k, test data 1.5k, settings list 1.0k. Over the 135k aim by about
13k after trimming (a first cut was 193k): stream 6 should aim at about 150k to land near 1.38 M.

| Piece | Files | Chars |
|---|---|---|
| `pkg/metrics`: the text format in full (`WriteText`, HELP/TYPE, escaping, `Gather`, `TextHandler`), histograms (`NewHistogram`, `Observe`, `Snapshot`, cumulative buckets), a scrape parser (`ParseText`, `Value`); `deploy/alerts.yaml` loaded and checked (`LoadAlerts`: name, severity, `for`, summary, runbook exists) and its expressions parsed and evaluated between two scrapes (`ParseExpr`, `Eval`: instant, `rate`, `increase`, counter restarts) | `exposition.go`, `histogram.go`, `parse.go`, `alerts.go` + 2 tests | 39.6k |
| `pkg/kafkax`: a group's commits and lag counted as the runner resumes (commit, or log start without one or below it), `GroupLag`, `PublishLag` (the `consumer_lag` gauge ConsumerLagHigh reads); ACL checks (`ServiceNeeds` from a services.yaml entry, `Allowed`/`Missing` with the authorizer's rules: deny wins, ALL, implied DESCRIBE, `User:*`, `*`, prefixed patterns, hosts; `DescribeGrants`, `CheckService`); the settings test | `admin.go`, `acl.go` + 3 tests | 22.4k |
| `pkg/pg`: SQLSTATE classes (`Code`, `IsUniqueViolation`, `IsSerialization`, `IsDataError`, `IsTransient`, `Describe`), transactions with isolation, read-only, `SET LOCAL` timeouts and bounded retry of serialization failures (`Tx`, `Snapshot`), `Savepoint`, advisory locks (`LockKey`, `TryLock`, `AcquireLock`, `WithLock`, `Holder` from `pg_locks`) | `errors.go`, `tx.go`, `lock.go` + unit and `-tags integration` tests | 28.5k |
| `pkg/ledger`: `Lint` (a step against the repository: declared/retired topics and dead-letter topics, other teams' topics and subjects, config names and value shapes, no partition count, seeks on declared topics and partitions, no delete of a live service's group, owned subjects stay FULL, SQL data only and no transaction control, op names, services; warnings for seeks of unknown groups, pauses not resumed, skipped numbers, placeholder descriptions, configs topics.yaml would set back) with `Statements` (comment/quote/dollar-aware split); `NewPlan`/`WriteText`/`Summary` (a deploy's order: pre steps, migrations, post steps) | `lint.go`, `plan.go` + 2 tests, `testdata/lint/` | 37.3k |
| `pkg/registry`: offline history check of owned subjects (`CheckHistory`, `CheckVersions` at FULL, FULL_TRANSITIVE, BACKWARD, FORWARD with hamba's verdicts; ADR 0001 rule 5 as its own finding), `WriteHistoryReport` | `history.go` + test | 13.4k |
| `pkg/dlq`: `Summarize` (by reason, consumer, origin partition, envelope, span, undated), `Sorted`, `OriginRanges` (runs of consecutive origin offsets per partition) | `stats.go` + test | 8.1k |
| `deploy/env/streamyard.env`: every `SY_` setting the code reads and who sets it, as comments (the two settings lines unchanged; graders' `env_file` reads only non-empty `KEY=VALUE` lines) | 1 | 1.0k |

**Checks.**
- `go test ./...` (main, uncached, `golang:1.26.10` on `sx-go` caches): **11.4-12.4 s** at the base
  and at every gold's end state; new packages' tests about 1.5 s (1.2 s of it is the alert test that
  runs the real runner). `go vet ./...` and `go vet -tags integration ./pkg/pg/` clean; gofmt clean;
  no new module (`kmsg`, already in go.sum, is imported directly by `acl.go`).
- `pkg/pg` integration tests (Postgres 17.12 `gs5-pg`): green at all nine states.
- In the workstation (devstack `gs5`, issued credentials): `go test ./...` green at the base.
- Deploy at the base (devstack `state SX-01`): reset 6.45 s, deploy 3.46 s (end states 2.9-5.3 s).
  `streamctl verify`: `sy-gate: ok (13 rules, 173 Go files, 30 migrations)` at the base and ok at
  every gold's end state (`state <t> --gold`: 173-180 Go files, 31-35 migrations).
- **Golds: all eight apply** in order on the final tree (`~/gs5/goldloop.sh`), with build, vet,
  `go test ./...` and the pg integration tests green at the base and after each.
- Forbidden-string scan (plan list, broadened to `kiosk`, `firmware`, `weight`, `shipment`,
  `stock`, `local time`, `wall clock`, `doubled`, `duplicate`, `truncat`, `reuse`, warehouse cities,
  `2026-11`, `FIN-`, ticket amounts, and 41/205/214/277/303/311/608/611/1412 as substrings): clean
  over every new file. Generator literals and numbers compared with the new files' tokens: shared
  ones are base topic/group/subject/column names, enum and reason words, Avro and topic config keys,
  the plan's stores 207/209 and generic numbers. Renamed on the way: ledger test steps numbered
  0205/0303/0608 (store ids and a count as substrings), a `loyalty` test subject, a test counter
  value 41, a comment saying "doubled".

**Leak judgments.** Nothing here reads production or prints a value: the libraries are called by
their tests only. The ledger lint and the history check state ADR rules (0001 rules 3 and 5, 0005,
0008, 0015, C7) over the tree's own files; they say nothing about which writer, record or step a
ticket needs. They pass on every gold's steps and schemas, and would fail an end state that breaks
those rules (an owned enum widened in one version, a sql step with DDL, a deleted topic still
declared), as the registry or the gate would at deploy.

**Interlocks planted** (all pass at every gold's end state):
- `pkg/ledger/lint_test.go:230` `TestTheRepositorysLedgerLints`: every step of `deploy/ops`
  (SX-02's 0042 through SX-08's 0050) lints without errors against the same tree's topics.yaml,
  services.yaml and dlq.yaml (SX-04's topic.delete needs orders.json retired, its group.delete a
  group no service runs; SX-07's seek a declared topic).
- `pkg/registry/history_test.go:137` `TestTheRepositorysContractsKeepTheirHistory`: every owned
  subject's versions stay FULL one to the next, enums widened in two versions (SX-01's v5/v6,
  SX-05's v7/v8).
- `pkg/metrics/alerts_test.go:23` alerts valid with existing runbooks; `:139` the runner's
  `consume_retries_total` makes ConsumerRetrying hold and DeadLettersRising not (a change to the
  runner's metric names, SX-05's file, fails here).
- `pkg/kafkax/settings_test.go:15`: a new `SY_` setting read by code must be listed in
  `deploy/env/streamyard.env`.

**Base bugs and observations (recorded, not fixed).**
1. `deploy/alerts.yaml`'s ConsumerLagHigh (`sy_consumer_lag`) and ApiErrors
   (`sy_api_errors_total`) read metrics no process emits (only the file names them).
   `kafkax.PublishLag` sets the first; nothing calls it.
2. `metrics.Handler` writes label values with Go's `%q` and turns `"` into `'`: not the text
   format's escaping (`\\`, `\"`, `\n` only), so a tab or control character in a key comes out
   Go's way (`\t`, `\x01`), which Prometheus does not read back.
   `TextHandler` writes the format; Handler is unchanged.
3. `consume_dead_letters_total` puts topic and reason in one `key` label (`"<topic> <reason>"`), so
   an alert cannot select a reason without a regex.
4. `streamctl up` does not read `deploy/env/streamyard.env` (only the graders' `System` does), so a
   value set there reaches graded processes but not `up`'s.

**Left undone.** `internal/audit` (retention, search) and `internal/payments` (reports): not built,
to stay near the size aim; stream 4's `/v1/dead-letters` and `/v1/payments/summary` already cover
search and per-dimension reports. No new alert in `deploy/alerts.yaml` (the emitted counters are
covered; an alert on an unemitted metric would repeat bug 1). A dead-letter topic reader in
`pkg/dlq` was written and dropped (streamctl's `readLetters` does it). streamctl does not call the
new libraries (its files are stream 3's).

**Hand-off.**
- Stream 6: runbooks can cite `go test ./pkg/ledger -run Lint` before a release (and
  `ledger.NewPlan`'s order), `go test ./pkg/registry -run History` for a schema change,
  `kafkax.CheckService` for what a new consumer's identity needs from the platform (ADR 0014),
  `pg.TryLock`/`Holder` for one-at-a-time jobs, the settings list in `deploy/env/streamyard.env`.
  Keep examples generic (the lint testdata uses stores 901-905, `prices.v1`, `returns.v1`).
- Integration pass: `ledger.Lint`/`NewPlan` fit `streamctl deploy --rehearse` and `ops list`;
  `registry.CheckHistory` fits `check-schemas`; `dlq.OriginRanges` fits `dlq stats --by origin`.
- Box 4: `~/gs5/goldloop.sh` (gold loop, build/vet/test plus pg integration), `~/gs5/t.sh`
  (Postgres `gs5-pg` on 5435), `~/gs5/verify_all.sh` (verify at the base and every end state on
  devstack). Devstack `gs5` and `gs5-pg` are down.

## Stream 6: Docs (2026-12-07)

**Built** (new files, plus new sections appended to `docs/architecture.md`; no other existing file
edited): `environment/repo` grew from **1,230,640 to 1,355,863** characters (+125,223, the plan's
measure). Docs only: no Go, YAML or test changed. A little over the session's 80-120k aim after
two trimming passes (a first cut was 130k).

| Piece | Files | Chars |
|---|---|---|
| ADRs 0017-0028: processes (`procs.Main`, pools, stopping), logs (attributes, levels, no contents), tests (layers; the repository-checks table), Postgres access (`pkg/pg`: one pool, `SET LOCAL`, snapshots, error classes), one-at-a-time work (advisory locks, **status proposed**: nothing takes a lock yet), metric names (runner series, histograms, two endpoints, alert checks), service access (`kafkax.ServiceNeeds`/`CheckService`), ledger review (`ledger.Lint`, `NewPlan`), contract history (`registry.CheckHistory`), settings (`deploy/env/streamyard.env` and its test), looking without touching (read-only tools vs writers and their records), sandbox lifetime | 12 | 40.9k |
| Postmortems (all before 2026-10): broker disk full (2025-12-09), sandbox leak (2026-02-24), finance file on the 23-hour March day (2026-04-01), registry ACL change (2026-05-12), rebalance storm from a workstation member (2026-06-23), read API pool exhausted (2026-07-08) | 6 | 17.2k |
| Runbooks (new files): `alerts.md` (each alert, what it measures, how to see it without metrics), `broker-disk.md`, `access-denied.md` (401/403 vs 409; `rpk security acl list`), `postgres-connections.md`, `rebalances.md` (the runner's timeouts), `ledger-review.md`, `contract-review.md`, `finance-files.md` (`--check`/`--diff`/`--show`, `finance-status`) | 8 | 29.9k |
| `docs/services/`: README and one page per base process (sy-orders, sy-kiosk-json, sy-daily, sy-refunds, sy-payments, sy-audit, sy-api, sy-finance-export, sy-ops) | 10 | 22.6k |
| `docs/glossary.md`, `docs/onboarding.md`, `db/README.md`, `docs/architecture.md` (new sections: shared packages, tools, where things are written down) | 4 | 14.7k |

Stream 5's libraries are now cited where they are used by people: `go test ./pkg/ledger` and
`ledger.NewPlan` in ledger-review.md and ADR 0024, `registry.CheckHistory` in ADR 0025 and
contract-review.md, `kafkax.ServiceNeeds`/`CheckService` in ADR 0023 and access-denied.md,
`pg.Tx`/`Snapshot`/error classes in ADR 0020, `pg.Holder`/locks in ADR 0021 and
postgres-connections.md, the metrics exposition and alert checks in ADR 0022 and alerts.md. They
still have no code callers: wiring them, `internal/audit` (retention, search), `internal/payments`
(reports) and new alerts are outside this row's paths and were not built.

**Checks** (box 4, `~/gs6/`).
- **Rebase check** (`~/gs6/rebasecheck.sh`, run last, after the final rsync): all eight golds apply
  in order on the grown base, and all 55 known-bads apply (`git apply --check`, no fuzz) at their
  start states.
- Gold loop (`~/gs6/goldloop.sh`): `go build`, `go vet`, `go test ./...` green at the base and at
  every gold's end state, **11.2-11.3 s** each (`golang:1.26.10` on the `sx-go` caches).
- Devstack `gs6`: base (`state SX-01`) reset 5.24 s, deploy 2.6-3.4 s; `streamctl verify`
  `sy-gate: ok (13 rules, 173 Go files, 30 migrations)`; `go test ./...` green in the workstation.
  `verify` ok at every gold's end state (`~/gs6/verify_all.sh`: 173-180 Go files, 31-35
  migrations; deploys 2.6-5.0 s).
- Runbook commands tried at the base on devstack: `doctor --only identity`, `schemas show
  --versions`, `topics show`, `sy-ops list`, the `pg_stat_activity` query, `rpk security acl list`
  and `rpk cluster logdirs describe --aggregate-into topic` (login shell), `go test ./pkg/ledger
  ./pkg/registry -run 'Lint|History'`. `rpk cluster health` is refused (the admin API is the
  platform's), so broker-disk.md does not use it.
- Every file reference in the new docs exists (script over paths and runbook names). Every
  function, test, flag, endpoint field and log message cited was checked against the code
  (`/v1/status` pool is `.database.pool`; `groups describe` shows members, not assignment).
- Forbidden-string scan (plan list, broadened to `weight`, `firmware`, `local time`, `wall clock`,
  `stock code`, `SaleTime`, `doubl`, `duplicat`, `truncat`, `reuse`, warehouse and store cities,
  warehouse ids, `FIN-`/`INC-`, `2026-11`, ticket amounts, and 41/205/214/277/303/311/412/608/611/1412
  as numbers): clean over every new file. Generator literals and numbers compared with the new
  files' text: shared ones are base topic/group/table/column names, header names, reason words and
  generic numbers (`304` is HTTP's). Changed on the way: two postmortem times `:41`, a
  `0031_...` migration in an example (SX-01's number), a glossary entry for stock codes (removed).

**Leak judgments.**
- Nothing describes production data or its history. Postmortem dates avoid the production
  ledger's step dates, and no postmortem matches a ledger step (no retention, segment, seek,
  reason-code or directory change). The rebalance storm uses sy-payments, not refunds.
- **Rules must hold at every gold's end state** ("our documented rules still hold"). New ADRs state
  only rules the golds already meet (procs.Main, pools through `pkg/pg`, ledger lint, contract
  history, settings list, read-only tools), or are marked proposed (0021). Dropped on the way: a
  rule that every API route is in `routes_extra.go` and docs/api.md (SX-03/06/07 add routes in
  `handlers.go` undocumented), a "natural keys in every table" claim (refunds' serial id is
  SX-02's), "transactions never wait on Kafka" (TxSink sends letters inside its transaction).
- **Pages for services the golds change point at the source of truth** instead of restating it:
  sy-daily's day is "as ADR 0004 defines it" (SX-07 changes ADR 0004 and SX-08 uses it; a page
  saying `DayOf(occurred_at)` would contradict the documented rule at SX-08's start), and its
  dead letters "as its entry says" (SX-08 adds them); sy-refunds' consumption and exemptions are
  "read `cmd/sy-refunds/main.go`, see the allowlist"; no page says how a record that does not
  decode is handled.
- Softened as hints: contract-review.md no longer says "a field whose unit or time zone changes is
  a new field" (SX-03/SX-07 cruxes) or recommends `null`-default unions/0 defaults (SX-03's hamba
  trap, deviation 8); the DST postmortem no longer has finance comparing orders with daily totals
  (SX-08; stream 4 kept that comparison out of every tool).
- On one screen that the base already shows: sy-orders/sy-payments pages restate validation rules
  from `orders.Validate`/`payments.Validate`; sy-refunds restates the integration note's "refund_id
  identifies a refund".

**Interlocks planted.**
- ADR 0019's table names the repository-check tests every end state keeps green; ADRs 0024-0026 make
  `TestTheRepositorysLedgerLints`, `TestTheRepositorysContractsKeepTheirHistory` and
  `TestEverySettingTheCodeReadsIsDocumented` documented rules (all pass at every end state).
- `docs/runbooks/alerts.md` mirrors `deploy/alerts.yaml` (a change to an alert updates its table).
- **Stale after SX-04** (the integration pass may extend SX-04's gold): `docs/services/sy-kiosk-json.md`
  (remove), its row in `docs/services/README.md`, `db/README.md`'s "sy-orders, sy-kiosk-json" for
  `orders`. Nothing reads them in a test or grader.

**Base bugs and observations (recorded, not fixed).**
1. `streamctl up`, `down` and `status` key pid files by service and replica only
   (`var/run/<service>.<n>.pid`), not by namespace: in one checkout, a sandbox shell's `up` of a
   service already started for the deployed environment says "already running", and `down` in a
   sandbox shell stops every process the checkout started. The docs say "stop the processes you
   started" rather than "run down".
2. The runner's periodic commits (`kgo.AutoCommitMarks`) fail without a log line of ours (no
   `OnCommit` callback); only a failed revoke or final commit is logged.
3. `/healthz` pings through the request pool, so a full pool fails the health check (described in
   the API postmortem as history; the base behaviour is unchanged).
4. (stream 5's 1, still true) `ConsumerLagHigh` and `ApiErrors` read series no process emits;
   alerts.md describes the expressions and gives a tool view for each, without claiming emission.

**Left undone.** Code callers of stream 5's libraries, `internal/audit`/`internal/payments`
additions and new alerts (not this row's paths). No runbook for DST or kiosk/device questions (kept
away from SX-07). Size is about 5k over the session aim.

**Hand-off (integration pass).**
- Docs to extend with golds: SX-04 (kiosk page), and optionally service pages for sy-shipments,
  sy-stock, sy-minutes from SX-03/06/07 (golds would add them; not needed for any check).
- Re-probe note: the new docs add no fact; the static-leak re-probe should still see the kiosk
  clock only via the retired JSON path's comment (D4k).
- Box 4: `~/gs6/goldloop.sh`, `~/gs6/rebasecheck.sh` (golds + 55 known-bads, apply-check),
  `~/gs6/verify_all.sh`, `~/gs6/t.sh`. Devstack `gs6` is down.

## Integration pass (2026-12-07, the builder)

**Box.** The Mac's `sequences/streamyard/` and the box's were compared with an rsync dry run
(`--delete -n`): no file differs and none is missing on either side, so stream 1's one `--delete`
sync removed nothing the box needed. Every sync since is without `--delete`.

**Stream 5's libraries, wired or removed** (D6). Callers in real paths, each with a test:

| Library | Caller now |
|---|---|
| `pkg/ledger` `Lint`, `LoadContext`, `Errors` | `streamctl ops lint` (`internal/streamctl/ops_review.go`), with `internal/ops`' registered operations; `doctor --only repo` (`ledger lint` line) |
| `pkg/ledger` `NewPlan`, `WriteText`, `Summary` | `streamctl ops plan`: what the next deploy runs, read in one `pg.Snapshot` |
| `pkg/registry` `CheckHistory`, `WriteHistoryReport` | `streamctl schemas history [SUBJECT...]`; `doctor --only repo` (`contracts` line) |
| `pkg/dlq` `Summarize`, `OriginRanges` | `streamctl dlq stats` (its summary line; `--by range`) |
| `pkg/metrics` `TextHandler` | the `/metrics` endpoint of every process (`metrics.Serve`); the old one-line handler and its two tests removed (its `%q` escaping was base bug stream 5 #2) |
| `pkg/metrics` `NewHistogram`, `ObserveSince`; counters | the read API's `s.read`: `sy_api_request_seconds` by route, `sy_api_errors_total` on 5xx (ApiErrors now reads an emitted series) |
| `pkg/metrics` `LoadAlerts`, `ParseExpr`, `Eval`, `ParseText` | `streamctl alerts [--scrape URL --over D]`; `doctor --only repo` (`alerts` line) |
| `pkg/kafkax` `GroupLag`, `PublishLag` | `procs.Main`: a consumer with `SY_METRICS_ADDR` publishes `sy_consumer_lag` every 30 s (`internal/procs/lag.go`; ConsumerLagHigh now reads an emitted series). Without an endpoint nothing runs, so graded processes are unchanged |
| `pkg/kafkax` `CheckService` (`ServiceNeeds`, `DescribeGrants`, `Missing`) | `doctor --only identity` (`access` line) |
| `pkg/pg` `IsTransient`, `IsDataError`, `Describe` | the read API's `s.read`: 503 with `Retry-After` for a transient database error, 400 for a data error, `Describe` in the log line; `ops plan`'s error |
| `pkg/pg` `Tx`, `Snapshot` | `streamctl ops plan` |
| `pkg/pg` `WithLock`, `Holder` | `finance.ExportLocked` (`internal/finance/lock.go`), used by `sy-finance-export` and `streamctl finance export` (pool 3: one connection holds the lock); ADR 0021 now accepted for the export |
| `pkg/pg` `Savepoint`, `Constraint`, `IsUniqueViolation` | **removed** with their tests: no natural caller (TxSink has its own savepoints in SX-05's file) |

Docs follow: ADR 0021, 0022, 0024, 0025, 0027, 0028; runbooks `streamctl.md`, `ledger-review.md`,
`contract-review.md`, `access-denied.md`, `sandbox.md`; `docs/api.md` (503 and 400).

**Leak judgments** (each view run at the SX-04, SX-05, SX-07 and SX-08 start states on devstack):
- `streamctl lag`: the lag, partitions behind and oldest unread broker time of each service group,
  what `groups lag` shows per group. At SX-05 it shows orders-sink 1,617 behind on 1 of 6
  partitions since 14:02:11 on the 28th (the request says so); nothing about the writer or the
  records. `lag --all` lists the `order-minutes` prototype group with its October offsets, as
  `groups list` does (D7 is designed to be found that way). Kept.
- Read API: no endpoint exposes broker time, device, firmware, source or schema id; `/v1/orders`
  search shows `placed_at` only; `/v1/days/{day}` shows stored totals per store for one date
  (SX-08 is pressure, and its request names store 214's day). Kept.
- `finance-status`: run counts and file state only (stream 3 removed the totals). It shows that
  20-26 November were exported twice, the second time on 27 November 09:20-09:26: SX-08's replay
  date, which `replay_audit` and `ops list` show in one line each (pressure ticket). Kept.
- `pkg/money/money.go` doc examples and `money_test.go` now use 1637.25 and GBP 2984.10 (were
  SX-07's 1912.40 and SX-08's 5418.60).

**SX-04's gold extended**: it deletes `docs/services/sy-kiosk-json.md` and its README row, and
updates `db/README.md`, `docs/architecture.md` (flow diagram, process table, sy-daily's topics)
and ADR 0015's key table, which still described the kiosk JSON path after the retirement.

**Base bugs** (the three named; none is planted, no ticket or grader depends on them; fixed):
1. `deploy --component migrate` on an empty database: `Migrate` now runs every migration first
   and then the pre-phase steps when `ops_applied` does not exist yet; an existing database keeps
   pre-phase steps first. Test `TestMigrateAnEmptyDatabase` (integration).
2. `streamctl produce --partition N`: `ManualPartitioner` when given (was ignored by the sticky key
   partitioner). Checked on devstack: `--partition 2` and `--partition 0` land there.
3. `streamctl up/down/status` across sandboxes: pid files and logs are under
   `var/run/<namespace>/` and `var/log/<namespace>/` in a sandbox shell (`procs.RunDir/LogDir`),
   so each shell starts, lists and stops its own. Checked on devstack; test
   `TestRunDirectoryFollowsTheNamespace`.
The other recorded bugs stay as recorded (none blocks a ticket).

**A grader-breaking defect from stream 5, fixed.** `pkg/kafkax/acl.go` imports `kmsg` directly
while `go.mod` listed it `// indirect`. With `-mod=readonly` (every stream's loop) that builds; the
graders build the start tree's streamctl as `sygrader` with `-mod=mod`, which rewrites `go.mod` and
cannot (permission denied), so the first validation of the grown sequence failed every condition of
every ticket at setup. `kmsg` is now a direct requirement (no new module), and the gold loop also
builds with `-mod=mod` and fails if `go.mod`/`go.sum` change.

**Checks.** Golds regenerated from the work chain (all eight apply; all 55 known-bads apply at
their start states). Gold loop (`~/sxint/goldloop.sh`): build, vet (both tag sets), gofmt,
`go test ./...` (11.9-12.5 s) and every package's integration tests green at the base and at all
eight end states. `streamctl verify` ok at the base (179 Go files) and every end state (179-186).
Reachability probes: SX-02..SX-08 reachable. Size: **1,376,088** characters (plan's measure).
`validate_ticket` (after the go.mod fix): all eight PASS, 71 conditions (nop 0, reference 1, all 55
known-bads 0), 6.1-23.9 min each. Static-leak re-probe prepared (SX-03, 05, 06, 07; three runs
each; no `* 2*` file in the trees).
`validate_chain --offline --paired`: PASS (oracle 8/8, nop 8/8, fresh 8/8; grading 24-95 s, nop
SX-08 258 s).
