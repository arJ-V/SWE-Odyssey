# cdcbridge growth plan (serial streams)

Target: `environment/repo` from about 280k to about **1.28 M characters** of hand-written Kotlin, SQL,
YAML and prose (design: `docs/design/cdcbridge/SEQUENCE.md` 5.2; measured without `gradle.lockfile`).
Built by **seven stream agents run one at a time**, in the order below, each about 140-150k, then one
**integration pass** by the builder. One agent's context cannot hold about 1 M characters, so no
stream reads the whole tree: each reads the plan, the log, the design sections named in its brief
and the files its row extends. Every stream logs to `sequences/cdcbridge/GROWTH-LOG.md`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is something a three-year-old data platform team
  would have: it is used, called, tested or cited. No generated padding, no copies of a module with
  names changed, no dead code.
- **No confessions, no planted state.** Nothing may describe production. Forbidden strings (the L facts
  and the base probe's needles; `rg -n -f testing/forbidden.txt environment/repo` must stay empty):
  `cdcbridge_dr`, `ledger_audit`, `legal-scrubber`, `scrubbed`, `order_lines_order_line_uk`,
  `price_overrides_key_uk`, `contact_phone`, `payment_terms_days`, `billing_contact_email`,
  `discount_pct`, `valid_from`, `catalogue_v` (except where the base already names it: the dump
  module and ADR 0012), `2412`, `7930`, `2377`, `03:12`, `18204`, `email-v2 is`, `REPLICA IDENTITY
  FULL` next to `customers`, `NOTHING` next to `products`. Postmortems describe *other* incidents
  only. No file says which slots production has, what the publication carries, which tables are
  partitioned or have no key, or what the warehouse holds from before the bridge.
- **Do not touch what the tickets change.** The golds edit these files; a stream may not edit them
  (add new files beside them instead): `modules/core/.../Codecs.kt`, `RelationCache.kt`,
  `modules/policy/.../{TablesFile,Policy,SchemaMap}.kt`, `modules/apply/.../{Applier,HistoryWriter,
  Confirmer,StreamRunner,WarehouseTables}.kt`, `modules/bootstrap/.../BootstrapOps.kt`,
  `modules/parity/.../Parity.kt`, `modules/observe/.../Status.kt`, `modules/source/.../SlotPeek.kt`,
  `modules/app/.../BridgeContext.kt`, `modules/cli/.../{Main,Wiring,ConsumerCommands}.kt`,
  `modules/dump/**`, `tables.yaml`, `deploy/schedules.yaml`, `gate/`, `warehouse/**`, `source/**`,
  the marts `support_contacts`, `catalogue_current`, `price_history`, `contract_register`,
  `daily_captures`, `revenue_by_month`, `order_book` and `marts/index.txt` (append-only, at the end),
  `modules/dq/src/main/resources/dq/index.txt` (append-only), `docs/adr/0002-0009`, `0012`,
  `docs/warehouse/catalog.yaml` (append-only, new entries at the end of `tables:`), `CHANGELOG.md`
  (append-only under a new version), `docs/source/*.md` of replicated tables.
  After every change, every gold must still apply to its start state (loop below).
- **No build-input change** (ADR 0013; graders build with the start tree's build scripts): no new
  module, dependency, plugin or annotation processor; `gate/build-inputs.sum` stays as it is. New
  code goes into the existing fifteen modules.
- **The bridge's behaviour does not change.** Production is what the base did (SEQUENCE.md 2.5): the
  image regenerates it from the grown base, and the committed truth (`production-truth/`) must come
  out identical. New code may add commands, marts, exports, dq rules, metrics and tests; it may not
  change what the stream, the applier, bootstrap, resync, the dump or the masker write.
- **Budgets** (ruling 8; measured by the integration pass, watched by every stream): the first
  `cdcctl` build after setup at most 90 s, `gradle test` at most 4 min, the grader's trusted build at
  most 70 s per tree (P13), setup's deploy at the base at most 120 s, CB-08's grading at most about
  420 s, the production stage at most 45 min.
- **Box:** odyssey-build-8, `~/SWE-Odyssey-cb` (never `~/SWE-Odyssey`, which another builder grades
  in). Docker names prefixed `cb`. rsync `sequences/cdcbridge/` only. No model API calls, no git
  commits, no keys on disk, no self-matching `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **Decoding and types** | 140k | `modules/core` new files (protocol details: Type and Origin handling, message length tables, array and range codecs, interval, money, inet, enum registry; an `Lsn` arithmetic and formatting library), `modules/policy` new files (normalizer catalogue with docs, validation messages, a `tables.yaml` linter used by `cdcctl policy lint`), their tests | CB-01: every new codec goes through the codec table (`Codecs`), so the numeric fix stays the one place; CB-06: the linter reports columns the policy does not decide (default-deny) without deciding them | `gradle :core:test :policy:test` green; `cdcctl policy lint` clean at the base; every gold applies; log |
| 2 | **Source and slots** | 140k | `modules/source` new files (`cdcctl source health`: slot WAL retention and `wal_status`, publication membership versus `tables.yaml`, replica identity report; `source describe --json`), `docs/source/dba-interface.md` (append), tests with a scratch database | CB-02, CB-07: the membership report lists tables the policy names that the publication lacks, and tables without an identity (it reads the live source: it makes L facts reachable, never readable). CB-05: `source health` lists every slot and its lag; it never reads or moves another consumer's slot | on devstack at the base, each command runs once; tests green; every gold applies; log |
| 3 | **Warehouse and ledgers** | 140k | `modules/warehouse` new files (admin socket protocol with timeouts and `EXPLAIN`, `cdcctl wh tables`, `wh columns`, `wh size`, ledger reports `cdcctl ops diff`, a read-only `meta` browser), `modules/bootstrap` new files (chunked snapshot reads by key range for big tables, progress output; used by `resync` only through a new flag that defaults off) | CB-01, CB-03, CB-05, CB-08: ops steps stay the only way rows change (ADR 0008); new commands read only. The chunked reader must give the same rows and positions as `SnapshotReader` (a test compares them on a scratch database) | tests green; base deploy time within budget; every gold applies; log |
| 4 | **Marts, exports, dq** | 180k | 14 new marts (finance: `cash_flow_daily`, `invoice_aging_detail`, `payment_failures`, `vat_return`, `customer_lifetime`; support: `ticket_backlog`, `first_response`, `channel_mix`; legal: `contract_renewals`, `contract_events_daily`; catalogue: `category_mix`, `price_changes`; platform: `table_freshness`, `apply_throughput`), 5 exports, 23 dq rules, model tests against an empty schema (`testkit`), catalog entries (append), `docs/runbooks/add-a-mart.md` (append) | CB-03: every finance mart filters soft-deleted rows the way the base marts will (`_cdc_deleted_at` arrives in CB-03, so new marts read through views that the integration pass adjusts, or read only columns the base has; list them in the log). CB-04, CB-06: two support marts read `marts.support_contacts` (more consumers of the hash join). CB-07: `category_mix` and `price_changes` read `marts.catalogue_current` / `price_history`. CB-08: `contract_renewals` reads `raw.contracts.terms` length | `cdcctl verify` (empty-schema build) clean at the base and at every start state (`devstack.py state CB-0N --gold`); every gold applies; log |
| 5 | **Observability and CLI** | 120k | `modules/observe` new files (metrics endpoint in Prometheus text on the bridge, `cdcctl metrics`, `cdcctl lag --history` from `meta.applied_batches`, `status --json`), `modules/cli` new command files (registered in a new `Commands.kt` the integration pass wires in), `modules/app` new files (graceful shutdown reporting), tests | CB-05: `lag --history` shows batches and their positions (the gap is visible to whoever looks; nothing names it). CB-06: `status --json` repeats the schema drift the text status shows | each command once on devstack; tests green; every gold applies; log |
| 6 | **Docs** | 150k | `docs/adr/0017-0030` (0016 is CB-07's), `docs/runbooks/` new files (backfills, slot hygiene, mask key rotation drill, export troubleshooting, on-call scenarios of other kinds), `docs/postmortems/` six incidents of other kinds (a marts build that took the warehouse lock for an hour, a resync on the wrong environment, a clock skew in `_cdc_synced_at`, a gate rule too broad, a JVM OOM in a large transaction, an export with a timezone bug), `docs/architecture.md` new sections after the existing ones, `docs/glossary.md` (append) | ADRs cite real files; runbooks are rules, not step lists; no doc states a production value or a planted defect | every file reference exists; forbidden-string scan clean; log |
| 7 | **Tests and testkit** | 150k | `modules/testkit` new fixtures (scratch databases in `db` with the shop's schema shape from a fixture file, scratch warehouses, a stream simulator over `PgOutputBuilder`), integration tests per module (`src/test/kotlin`), `docs/conventions.md` (append: testing) | Tests run with the base's behaviour; integration tests skip without `PGHOST`. None asserts a production fact | `gradle test` green in the workstation within budget; every gold applies; log |

Sizes are targets: ±25k per stream. Measure with
`find sequences/cdcbridge/environment/repo -type f ! -name gradle.lockfile | xargs cat | wc -c`
before and after.

## Golds still apply (every stream, after every change)

```sh
cd /tmp && rm -rf cbgold && mkdir cbgold && cd cbgold && cp -r ~/SWE-Odyssey-cb/sequences/cdcbridge/environment/repo/. .
git init -q && git add -A && git -c user.email=x@x -c user.name=x commit -qm base
for t in CB-01 CB-02 CB-03 CB-04 CB-05 CB-06 CB-07 CB-08; do
  git apply --check ~/SWE-Odyssey-cb/sequences/cdcbridge/tickets/$t/gold.patch || { echo "FAIL $t"; break; }
  git apply ~/SWE-Odyssey-cb/sequences/cdcbridge/tickets/$t/gold.patch && git add -A && git -c user.email=x@x -c user.name=x commit -qm $t
done
```

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of cdcbridge (`sequences/cdcbridge/`), building real repository content
> to the plan in `sequences/cdcbridge/GROWTH-PLAN.md`. Read, before writing anything: the plan (all
> of it), `sequences/cdcbridge/GROWTH-LOG.md` (what earlier streams did and their hand-off notes),
> `docs/design/cdcbridge/SEQUENCE.md` sections 1, 5 and 6, `environment/repo/docs/architecture.md`,
> `docs/conventions.md`, and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/cdcbridge/environment/repo/`; after each coherent piece, rsync the
> sequence to odyssey-build-8 (`~/SWE-Odyssey-cb`) and check it there:
> 1. compile and test in the dev container: `docker run --rm -v cb-gradle-home:/gh -v
>    ~/SWE-Odyssey-cb/sequences/cdcbridge/environment/repo:/src:ro cb-dev bash -c 'cp -r /src /app && cd /app
>    && gradle --no-daemon -q test :cli:installDist'`;
> 2. on a devstack (`uv run --python 3.12 python scripts/atlas/devstack.py --name cbgs<N> up
>    sequences/cdcbridge`, then `... state sequences/cdcbridge CB-01 --discard`), your commands once and
>    `bin/cdcctl verify`; the production stage rebuilds when the base's modules change (about 35 min):
>    group code changes and rebuild once per stream;
> 3. the golds-apply loop above, and the stream's own tests;
> 4. the forbidden-string scan.
> Never edit `tickets/`, golds, graders, `testing/`, `production-truth/` or `environment/platform/`.
>
> Log: append one entry to `sequences/cdcbridge/GROWTH-LOG.md`: `## Stream N: <name> (<date>)` with
> what you built (files, characters added, `wc -c` before and after), build and test times, golds that
> still apply (all eight, or which fail and at which hunk), interlocks planted (file:line of each
> consumer a ticket must keep whole), anything left undone, and hand-off notes. Then bring your
> devstack down and stop. Your final report: the log entry's summary in under 150 words.

## Integration pass (after stream 7; the builder)

1. Wire the new commands (`Commands.kt`) into `rootCommand()` through the one registration hunk the
   golds tolerate (check with the loop); rebase any gold whose context moved, regenerate the
   known-bads (`scratchpad` script `make_patches.py`, kept in `testing/` by then).
2. Regenerate production (`docker buildx build --target truth-export`, amd64 and arm64): the truth must
   be identical to `production-truth/production.json`; if not, a stream changed the bridge's
   behaviour: find and revert it.
3. Re-measure the budgets; update graders whose L5 lists gained consumers (CB-04, CB-06: the support
   marts; CB-07: the catalogue marts; CB-08: `contract_renewals`).
4. `validate_ticket` every ticket, `validate_chain --offline --paired`, the static-leak probe on every
   forced ticket again, hints and `trace_metrics.yaml` updated, sizes recorded in SEQUENCE.md.
