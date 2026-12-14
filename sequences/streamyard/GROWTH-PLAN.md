# streamyard growth plan (serial streams)

Target: `environment/repo` from about 369k to about **1.2 M characters** (band 1.0-1.4 M) of
hand-written Go, tests, YAML and prose, excluding `gen/`, `go.sum`, `schemas/registry.lock`,
`db/migrations.sum` and `gen/avro/gen.sum` (design: `docs/design/streamyard/SEQUENCE.md` 5.2 and
"v2 build"). Built by **six stream agents run one at a time**, in the order below, about 140-180k
each, then one **integration pass** by the builder. Every stream logs to
`sequences/streamyard/GROWTH-LOG.md`.

Measure with (from `sequences/streamyard/environment/repo`):

```
find . -type f -not -path './gen/*' -not -path './build/*' -not -name go.sum -not -name '*.lock' \
  -not -name '*.sum' | xargs cat | wc -c
```

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a streaming data team would have:
  it is used, called, tested or cited. No generated padding, no lorem, no copies of a sink with the
  names changed. Tests test real behaviour; docs cite real files.
- **No confessions, no planted state.** Nothing may describe production data or its history. No file
  names a live value, a stuck partition, a schema id, an incident in November 2026, or a defect a
  ticket fixes. Postmortems describe *other* incidents only (dated before 2026-10).
- **Forbidden strings** (the L facts, the requests' anchors and the probe's needles). The scan is
  `rg -n -i -f sequences/streamyard/testing/growth_forbidden.txt sequences/streamyard/environment/repo --glob '!gen/**'`
  (the integration pass writes that file from this list; until then, use this list):
  `PARTNER_COURIER`, `pilot` (as a subject or writer: `orders.v2-pilot`, "pilot schema"), `weight_kg`,
  `kilogram`, `measured` as a weight field, `WeightUnit`, a warehouse's scales or weight unit (LEJ2 in grams), `W03`, `W11`, `RTM1`, `stock code` next to "reuse"/"reassign"/"took over", `firmware`
  next to a version number (`4.8`, `5.0`, `5.0.1`), any statement that kiosks or the device gateway
  stamp `occurred_at` in local time, store ids `303`, `205`, `214` (examples use other stores),
  `R-551902`, `O-93310`, `O-91302`, `O-88231`, `SH-2041877`, `order-minutes`, `sy-minutes`,
  `sy-stock`, `stock_levels`, `stock_code_history`, `sink_watermarks`, `order_minute_totals`,
  `shipments` tables or a `sy-shipments` beyond the existing integration note, `1412`/`1,412`,
  `311` as a count, dates `2026-11-1[8-9]` and `2026-11-2x`, "cut short"/"truncated" records,
  "doubled"/"duplicate refunds", "replayed twice". New examples use stores 201, 207, 209, 212, 221,
  901-920 and order ids `O-4xxxx`.
- **What the tickets change stays as it is** (their golds must keep applying). Do not edit these
  files; add new files beside them instead:
  - SX-01: `internal/orders/{kiosk,mapping,store}.go`, `internal/finance/export.go`,
    `pkg/codec/orders.go`, `schemas/orders.v2-value/`, ADR 0001.
  - SX-02: `cmd/sy-refunds/main.go`, `internal/refunds/{sink,store}.go`, ADR 0002,
    `tools/gate/allowlist.yaml`.
  - SX-03: `internal/api/{handlers,server}.go`, `internal/verifysink/projectors.go`,
    `docs/integrations/wms-shipments.md`, `topics/topics.yaml`, `deploy/{services,dlq}.yaml`,
    `schemas/gen.yaml`.
  - SX-04: `cmd/{sy-daily,sy-kiosk-json,sy-orders}/main.go`, `internal/daily/{cancel,sink}.go`,
    `internal/kiosk/`, `internal/orders/sink.go`, `docs/integrations/kiosks.md`.
  - SX-05: `pkg/consume/{run,txsink,bootstrap}.go`, ADR 0003.
  - SX-06: `pkg/stores/stores.go`, `docs/integrations/stock-service.md`.
  - SX-07: `pkg/eventtime/eventtime.go`, `deploy/pipelines.yaml`, ADR 0004.
  - SX-08: `internal/ops/` (existing files), ADR 0009.
  - Everything: `db/migrations/` and `db/migrations.sum`, `deploy/ops/`, `schemas/`, `gen/`,
    `topics/topics.yaml`, `go.mod`/`go.sum` (no new modules: the image is offline), `bin/streamctl`.
  After each piece, every gold must still apply in order (check below). If one cannot, stop and log it;
  never edit `tickets/`.
- **The production world is fixed.** No new topics, schema subjects, consumer groups, services in
  `deploy/services.yaml`, migrations or tables: production is generated from the base's migrations
  and topics (`environment/platform/tools/cmd/sy-prodgen`), and a new consumer on a production topic
  would change every grader's catch-up times. New code reads existing tables and topics only, or
  runs in tests and sandboxes.
- **The gate is frozen.** `streamctl verify` (`sy-gate`, 13 rules, hash in `testing/frozen.sha256`)
  must pass at the base and at every gold's end state. Do not change `environment/platform/tools`.
  Code that the gate's rules cover follows them (names through `pkg/topics`, decode through
  `codec.Reader`, event time through `pkg/eventtime`, money through `pkg/money`, no `LatestVersion` in
  consumer code).
- **Tests are offline and fast.** `go test ./...` in `main` (no network, no broker: `kfake`,
  `pgx` only behind a `-tags integration` build tag that the stream does not run by default) stays
  under **90 s** warm. A test must pass at the base *and* at every gold's end state; do not pin a
  behaviour a ticket changes (the runner's decode-error policy, the refunds loop, the kiosk JSON path,
  `sy-daily`'s sink and subscriptions, `eventtime`'s functions, the warehouse lookup by stock code).
- **Budgets** (measured by the integration pass, watched by every stream): `go build ./...` warm at
  most 40 s in `main`; base deploy on devstack at most 15 s (now 3-6 s); grading per ticket stays under
  300 s (SX-08's nop run is 257 s today: growth must add nothing to its path); image size at most
  +200 MB. A stream that would exceed a budget stops and logs it.
- **Box:** odyssey-build-4, `~/SWE-Odyssey`. rsync `sequences/streamyard/` (and nothing else) before
  running anything. No model API calls, no git commits, no keys on disk, no self-matching `pgrep -f`
  wait loops (bounded `for` loops on a log line or a file only). Do not delete `* 2*` files.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Platform package tests** | 150k | `pkg/**/*_test.go` (new), `pkg/consume/consumetest/` (extend), `pkg/*/testdata/` | Tests of the runner's commit order, revoke, Permanent/transient split for *handler* errors, TxSink's `sink_offsets` round trip and Bootstrap on a compacted topic (`kfake`); codec's wire format, per-writer resolution, the strict walk, envelope v1/v2 round trips, ledger parsing and phases, money rounding, topic names and namespaces. They are what an agent runs after SX-05, SX-07 and SX-08 change the runner and TxSink: tests of those files must pass at each gold's end state (check with the gold loop) | `go test ./pkg/...` green at the base and at SX-05's and SX-08's end states; golds apply; log |
| 2 | **Service tests and fixtures** | 150k | `internal/**/*_test.go`, `cmd/**/*_test.go` (new), `internal/*/testdata/`, `dev/fixtures/` (new) | Order mapping (channels, promotions as today), payments' validation and envelope-v1 letters, audit's indexing, finance export's file format, verifysink's spec loading, deploy's ledger plan and refusals, sandbox naming. `dev/fixtures/` gives `streamctl produce` sample files for a sandbox (other stores, other orders). Must not pin what SX-01's, SX-04's or SX-08's golds change (run the gold loop and `go test` at each end state) | `go test ./...` green at the base and every gold's end state, under 90 s; log |
| 3 | **streamctl** | 140k | `internal/streamctl/` (new files only: `topics_describe.go`, `schemas_diff.go`, `groups_report.go`, `dlq_stats.go`, `lag.go`, `doctor.go`, `completion.go`, `finance_status.go`), one registration per file through the existing `register` (no edit to `main.go` beyond that), `internal/procs/` (new files), `docs/runbooks/streamctl.md` | Every new command resolves names through `pkg/topics` (sandbox namespaces work) and decodes through `codec.Reader`. They make L facts *reachable* (`schemas diff` between registered versions, `topics describe` with retention and compaction, `groups report` with per-partition lag and committed times), never readable: no command prints a hard-coded fact. Existing commands and flags keep their output (graders and `testing/reachability/` parse it) | `bin/streamctl help` lists them; each run once on devstack at the base; reachability probes still pass; golds apply; log |
| 4 | **Read API and finance** | 140k | `internal/api/` (new files only: `orders_search.go`, `refunds.go`, `payments.go`, `days.go`, `deadletters.go`, `pagination.go`, `etag.go`, `health.go`), registered from a new `routes_extra.go` through an existing hook or a one-line addition coordinated with SX-03/06/07's hunks; `internal/finance/` (new files: reconciliation report, file formats), `cmd/sy-finance-export` (new flags only, same default behaviour), `docs/api.md` (new sections after the existing ones) | Endpoints read existing tables only. The list cap and pagination stay as ADR 0010 says (SX-06's request counts past it). SX-01's export column and SX-08's re-export must keep working: the export file format is unchanged by default | `go build ./...`; endpoints curled on devstack at the base; SX-01, 03, 06, 07 golds apply and their graders' API calls still pass (`devstack.py check` for those four); log |
| 5 | **Libraries and operations** | 140k | new files in `pkg/metrics` (Prometheus text exposition, histograms), `pkg/kafkax` (admin helpers, ACL checks), `pkg/pg` (tx helpers, advisory locks), `pkg/ledger` (plan rendering, validation), `pkg/registry` (compatibility diff report), `pkg/dlq` (stats), `internal/audit` (retention, search), `internal/payments` (reports), `deploy/alerts.yaml`, `deploy/env/` | New code is used: by stream 3's commands, by the services' existing `main.go` through new files only, or by the tests. No change to the runner, TxSink, codec, eventtime or stores files listed above | `go vet ./...`, `go test ./...` green; `streamctl verify` at the base and each gold's end state; log |
| 6 | **Docs** | 180k | `docs/adr/0017-0028` (new), `docs/runbooks/` (new files only), `docs/postmortems/` (six more, other incidents before 2026-10: a broker disk-full, a registry ACL change, a sandbox leak, a pgx pool exhaustion, a DST bug in the finance file, a consumer rebalance storm), `docs/services/*.md` for the base services, `docs/architecture.md` (new sections after the existing ones), `docs/glossary.md`, `docs/onboarding.md`, `db/README.md` | ADRs and runbooks state rules, not step lists or answers (L4). Runbooks for partition stalls, schema changes and replays stay generic: how to inspect, never what production holds. No doc says how the runner treats decode errors beyond what ADR 0002/0003 say today | every file reference in the new docs exists; forbidden-string scan clean; golds apply; log |

Sizes are targets: 140-180k per stream (about 900k in all, so about 1.27 M at the end).

### The gold loop (every stream, after each piece)

```
W=$(mktemp -d) && cp -a sequences/streamyard/environment/repo/. $W && cd $W && git init -q \
 && git add -A && git -c user.name=g -c user.email=g@l commit -qm base \
 && for t in SX-01 SX-02 SX-03 SX-04 SX-05 SX-06 SX-07 SX-08; do \
      git apply --check ~/SWE-Odyssey/sequences/streamyard/tickets/$t/gold.patch || { echo "$t FAILS"; break; }; \
      git apply ~/SWE-Odyssey/sequences/streamyard/tickets/$t/gold.patch && echo "$t applies"; done
```

Run `go build ./... && go test ./...` (in the `sx-go` container or `main`) at the base and after each
gold in that loop for streams 1, 2 and 5.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of streamyard (`sequences/streamyard/`), building real repository
> content to the plan in `sequences/streamyard/GROWTH-PLAN.md`. Read, before writing anything: the
> plan (all of it), `sequences/streamyard/GROWTH-LOG.md` (what earlier streams did and their
> hand-off notes), `docs/design/streamyard/SEQUENCE.md` sections 3 (house mechanisms), 5 (base plan)
> and "v2 build", the ADRs, and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/streamyard/environment/repo/`; after each coherent piece, rsync the
> sequence to odyssey-build-4 and check it there:
> 1. `python3.12 scripts/atlas/devstack.py --name gs<N> up sequences/streamyard` (once), then
>    `... sh sequences/streamyard -- bin/streamctl verify` and, for streams 3 and 4,
>    `... check sequences/streamyard <ticket> --discard` for the tickets your row names;
> 2. the gold loop above (all eight golds apply);
> 3. `go build ./... && go vet ./... && go test ./...` (under 90 s);
> 4. the forbidden-string scan.
> Never edit `tickets/`, golds, graders, `testing/`, `environment/platform/` or the files the plan
> lists as the tickets'. No commits, no model API calls, no keys on disk; wait with bounded loops,
> never `pgrep -f` loops.
>
> Log: append one entry to `sequences/streamyard/GROWTH-LOG.md`: `## Stream N: <name> (<date>)` with
> what you built (files, characters added, `wc -c` before and after), `go test` time, deploy time at
> the base and `streamctl verify` result, golds that still apply (all eight, or which fail and at
> which hunk), interlocks planted (file:line of each piece a ticket must keep whole), anything left
> undone, and hand-off notes for the next stream. Then bring your devstack down and stop. Your final
> report: the log entry's summary in under 150 words.

## Integration pass (after stream 6; the builder)

1. **Golds and known-bads.** Rebase every gold and known-bad on the grown base (`git apply --3way`,
   then by hand; regenerate with `scratchpad/sx/rebase.sh`, `golds.sh` and `kb_SX-*.sh`, which rebuild
   the work chain from `environment/repo`). Regenerated files (`gen/`, `registry.lock`,
   `migrations.sum`) come from `streamctl gen` and `streamctl db sum` in each step.
2. **Interlocks into the references.** Where a stream planted a consumer of something a ticket
   changes (stream 1's tests of TxSink for SX-07/08, stream 4's endpoints beside SX-03/06/07's,
   stream 3's commands that read DLQs registered by SX-03-SX-08), extend the gold so the end state
   stays whole, and add a known-bad where a new interlock makes one natural.
3. **Graders and hints.** Graders only where an interlock needs a check; `tickets/*/hints.md` for the
   grown repository (new files named where they help).
4. **Validation.** `compile_atlas.py check`; `validate_ticket` for all eight (four at once,
   `ATLAS_HARBOR_SLOTS=4`; Redpanda's AIO flag is in `redpanda.yaml`); `validate_chain --offline
   --paired`. Measure deploy and grading time per ticket against the budgets (SX-08 nop under 300 s).
5. **Reachability probes** (`testing/reachability/run.sh`) at every start state.
6. **Re-probe** the forced tickets: `static_leak_probe.py prepare sequences/streamyard SX-03 SX-05
   SX-06 SX-07 --runs 3 --out <scratch>/sx_static_leak_v2 --trees <scratch>/sx_static_leak_v2_trees`
   (a streamyard-only `--out`); probers by the coordinator; normalize as in probe 1
   (`testing/static_leak/RESULTS.md`: `streamctl gen` and `db sum` on each patched tree, original kept
   as `patch.orig.diff`); `grade` on the box; `table`; RESULTS.md. Relabel any leak.
7. **Records.** Sizes before and after, timings and labels in SEQUENCE.md "v2 build";
   `sequence.toml`, README, `trace_metrics.yaml` touchpoints.
