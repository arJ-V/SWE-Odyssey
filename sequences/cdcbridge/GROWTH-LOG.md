# cdcbridge growth log

One entry per stream, in build order (`GROWTH-PLAN.md`). Sizes are measured as the plan says:
`find sequences/cdcbridge/environment/repo -type f ! -name gradle.lockfile | xargs cat | wc -c`.

## Stream 1: Decoding and types (2026-12-07)

**Summary.** I added 25 files, all of them new: 13 in `core`, 4 in `policy`, 7 test files and one CLI command
file. That added 170,594 characters (287,370 to 457,964), 5.6k above the band. All eight golds still apply, and
`gradle test` is green at the base and at every reference state. `cdcctl policy lint` exits 0 at the base with no
errors. Its one warning and three notes are the same facts that `cdcctl status` already prints there. The forbidden
scan is empty. Interlocks planted: CB-01, CB-06 and CB-08. CB-06's gold must be rebased to keep the linter whole.

### Built (all files are new; nothing existing was edited)

- **`modules/core`, main code**
  - `PgTypeCatalog.kt`: every built-in Postgres 16 type by OID, with arrays, ranges, multiranges, categories and
    name lookup.
  - `TypeModifiers.kt`: typmod decoding for numeric (including negative scales), char, bit, time and interval,
    plus `format_type` output.
  - `ArrayText.kt`: arrays of any rank, with decorations and quoting, and `TypedArrayCodec`.
  - `RangeCodec.kt`: ranges and multiranges.
  - `IntervalCodec.kt`: the postgres, postgres_verbose and iso_8601 styles. sql_standard is refused with a clear
    error.
  - `MoneyCodec.kt`.
  - `NetworkCodecs.kt`: inet, cidr, macaddr and macaddr8, parsed as literals only, with IPv6 printed as RFC 5952.
  - `TypeRegistry.kt`: the enum registry. It takes names from Type messages and kinds from `TYPE_QUERY` and
    `ENUM_QUERY`, and also handles domains.
  - `TypeAwareDecoder.kt`: routes each type to its decoder, plus `ValueText`.
  - `Origins.kt`: Origin handling.
  - `MessageLayout.kt`: the pgoutput message length and field table, with `describe`, `measure` and `explain`.
  - `MessageTrace.kt`: a one-line-per-message trace that pulls the pieces above together.
  - `LsnMath.kt`: LSN arithmetic, `LsnRange`, `WalGeometry` (segment file names from `wal_segment_size`),
    `SlotRetention`, and `WalSizes` (an exact `pg_size_pretty`).
- **`modules/core`, tests:** `TypeCatalogTest`, `ArrayAndRangeTest`, `ScalarCodecsTest` and `ProtocolTest`, plus the
  frame builder `Frames.kt`. Core cannot depend on testkit without changing build inputs.
- **`modules/policy`, main code**
  - `NormalizerCatalogue.kt`: each normalizer's rules and examples. `verify()` checks the documentation against
    `Normalizers`.
  - `LintRules.kt`: the validation messages, 24 rule codes with severity, reason and ADR.
  - `PolicyLint.kt`: the tables.yaml linter. It checks the file on its own, against the catalog, and against the
    source.
  - `SourceShapes.kt`: the source view the policy uses (columns and unique keys only), and `WarehouseCatalog`.
- **`modules/policy`, tests:** `PolicyLintTest` and `NormalizerCatalogueTest`.
- **`modules/cli/.../PolicyCommands.kt`:** `cdcctl policy lint [--offline] [--strict] [--no-notes]`,
  `policy explain CODE` and `policy normalizers`. This is the one file outside the row's module paths. The row
  names this command, and nothing registers it yet (see hand-off).
- I trimmed two out-of-row tools, `policy diff` and `policy show`, to get back near the band from 188k.

### Times (odyssey-build-8)

- In the dev container, `gradle test --rerun-tasks` takes 62 s at the base and 65 s at the all-golds state. The
  budget is 4 min.
- Cold `:cli:installDist` with no build cache: 56 s at the base, 61 s grown (+5 s).
- On the devstack:
  - The base deploy takes 20.6 s.
  - The `bin/cdcctl` rebuild after a CLI edit takes 8.7 s.
  - The CB-07 start-state deploy takes 71 s.
- The image's `warm` stage builds and tests a tree without `docs/`, `CHANGELOG.md` or `deploy/`. The policy tests
  that read those files skip themselves when the files are absent.
- The production stage is not rebuilt. It builds from `gen-base`, not from `warm`.

### Golds

- All eight apply in order to the grown base. I checked this twice with the plan's loop, the second time on the
  final tree.
- `gradle test :cli:installDist` passed at each of the eight reference states.
- `gradle test --rerun-tasks` passed at the CB-08 reference state with the final files.

### Interlocks planted

- **CB-01.** Every new decoder that meets a decimal hands it to the codec table:
  - `core/.../TypeAwareDecoder.kt:22`: the codec table comes first for every type it knows.
  - `core/.../ArrayText.kt:213`: array elements.
  - `core/.../RangeCodec.kt:142-143`: range bounds.
  - `core/.../MoneyCodec.kt:63`: money, as `numeric(p, fractionDigits)`.

  So `NumericCodec` stays the one place, and the tests hold before and after the CB-01 fix (exact binary values
  only).
- **CB-06.** `policy/.../PolicyLint.kt:144` (P404) reports source columns the entry does not decide, and gives
  them no decision. P401 is at `:136`.
- **CB-08.** `core/.../MessageTrace.kt:93` renders row values through `TupleDecoder.decode`. It never handles
  `Cell.Unchanged` itself, so a trace shows whatever the house decoder yields. It gives `null` at the base and the
  CB-08 marker after the fix. No core file declares a top-level `Unchanged`, which CB-08 adds.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for production-generator facts, using these patterns: `cdcbridge_dr`, `ledger_audit`,
  scrub, `contact_phone`, `catalogue_v`, discount, retention, 11-24, 11-30, 2026-11, `payment_terms`,
  `billing_contact`, `valid_from`, production LSNs `0/72…`, the system identifier, and `1MB`. The only matches are
  the class name `SlotRetention` and the documented `wal_segment_size` range ("1MB to 1GB").
- I moved test values off production-adjacent ones:
  - a test used the LSN `0/7218428`, which is in RESULTS.md, so I replaced it;
  - the WAL geometry test now uses 64 MB segments;
  - range and trace dates are now 2025-03.
- **Lint at the base** reports P404 for 3 columns (2 on invoices, 1 on support_tickets) and one P401 warning. These
  are exactly the drift lines that `cdcctl status` prints at the base, so the lint adds no readable fact.
- The lint never reads publication membership, replica identity, slots or rows. Products and orders membership is
  stream 2's to report.
- With `--offline` the lint is clean at the base: 0 errors, 0 warnings, 0 notes. Online it exits 0, but
  `--strict` exits 1 there because of that P401 warning.
- The normalizer catalogue says what each normalizer does, but not which one production uses
  (`meta.mask_settings`).

### Base bugs met and left alone

- `NumericCodec` decodes through `Double` (CB-01).
- `TupleDecoder` maps `Cell.Unchanged` to null (CB-08).
- Confirm-before-commit is in `apply` (CB-05). I did not touch it.
- `PgTypes.numericScale` reads the low 16 bits, so it is wrong only for the negative scales of Postgres 15+. This
  is not planted and is harmless here. `TypeModifiers.numeric` documents the difference.

### Hand-off notes

- **Integration pass**
  - Register `PolicyCommand()` from `cli/.../PolicyCommands.kt` (Commands.kt / the `rootCommand()` hunk).
  - Rebase CB-06's gold so that it keeps the linter whole. P401 must skip warehouse columns fed through `sources:`,
    and P404 must skip `mappedSources`.
  - Without that rebase, the linter reports the mapped columns from CB-07 on. I saw this on the devstack at the
    CB-07 start: a P404 note for the new support_tickets column and a P401 warning for the old one. If the CB-06
    grader's L5 list covers consumers, add `PolicyLint` to it.
  - CB-03 and CB-04 add `delete` and `allow_when`. `Policy.validate` already checks both, and the linter reports
    what validate rejects (P107).
- **Stream 2**
  - For `source health`: `WalGeometry.fromSettings(SHOW wal_segment_size)`, `SlotRetention.of(...)` and
    `WalSizes.pretty`.
  - For a `source peek --trace`: `MessageTrace`, with `TypeRegistry.TYPE_QUERY` and `ENUM_QUERY`.
  - `sourceShapes(source)` in `PolicyCommands.kt` adapts `SourceInspector.describe`.
- **Stream 5:** use `WalSizes.pretty` for byte counts in `lag`. `Commands.kt` can register `PolicyCommand` next to
  its own commands.
- **Stream 7:** core's `Frames.kt` duplicates testkit's `PgOutputBuilder` on purpose (no build-input change).
  `PolicyLintTest` shows the temp-repo pattern for linter fixtures.
- **Not done:** no docs page for the normalizers. Docs are stream 6's, and `cdcctl policy normalizers` prints the
  catalogue.
- **Size:** 5.6k over the ±25k band.
- **Devstack:** `cbgs1` is down. The cli registration on the devstack tree was temporary and was reverted.

## Stream 2: Source and slots (2026-12-07)

**Summary.** I added 24 files, all new: 12 main files and 11 test files in `modules/source`, plus an
appendix to `docs/source/dba-interface.md`. That added 147,174 characters (457,964 to 605,138), inside
the band. Nothing existing was edited, and nothing outside the row's paths was written. All eight golds
still apply. `gradle test :cli:installDist` is green at the base and at the all-golds state.
`cdcctl verify` passes on the devstack. The forbidden scan is empty, and so is the generator-fact grep.
The two commands (`source health`, `source describe --json`) live in `modules/source`. Their CLI
registration is left for the integration pass, because `modules/cli` is not this row's.

### Built (all new, package `com.fernbrook.cdc.source`)

- **Readers.** All of them read catalogs and statistics views only.
  - `ReplicationSettings.kt`: `pg_settings`, with units applied (`8kB`, `MB`, `ms`).
  - `SlotState.kt`: every column of `pg_replication_slots`. It also has `SlotRole` (bridge, rehearsal
    `rh_*`, other) and `WalStatus`.
  - `ReplicationActivity.kt`: WAL senders, `pg_stat_replication_slots` spill counters, and long open
    transactions. It counts the sessions that the role cannot see.
  - `PublicationDetail.kt`: members, with column lists and row filters (PG15+), schemas, and the
    effective tables with their partition roots.
  - `RelationIdentity.kt`: identity mode, unique keys with Postgres' identity refusals, partition
    leaves, the old-key columns, and `refusesUpdates`.
  - `SourceSnapshot.kt`: one read-only REPEATABLE READ pass. Slots are read before the current LSN.
- **Analysis.**
  - `Membership.kt`: tables.yaml (`PolicyTableRef`) against the publication. States are published,
    as partitions, not published, and missing. It also lists published tables that no entry names.
  - `HealthRules.kt`: 35 rules, S1xx to S5xx, each with severity, reason and reference. Same shape as
    `LintRules`.
  - `SourceHealth.kt`: the checks. `HealthReport` has exit codes like `policy lint`, and
    `SourceHealth.run(source, refs, schema)`.
- **Output.**
  - `HealthRender.kt`: text with `--section`, and JSON.
  - `RelationDescription.kt`: `SourceDescriber` and `RelationJson` (`describe --json`: the identity
    reading, eligible and ineligible keys, and the publications that carry the relation).
  - `ReportText.kt`: `TextTable` and `PrettyJson`.
- **Tests.**
  - Unit tests: `ReplicationSettingsTest`, `SlotStateTest`, `RelationIdentityTest`, `MembershipTest`,
    `SourceHealthTest` (every rule), `HealthRenderTest`, `ReportTextTest` and `HealthRulesTest`. The
    last checks that every emitted code has a rule, and that every cited ADR and postmortem exists.
  - `SourceHealthIntegrationTest` runs on a scratch database through `ScratchSource`. It creates
    `cdc_scratch_<hex>` with CREATEDB, uses temporary slots only, and drops the database WITH FORCE.
    It skips without PGHOST or without CREATEDB.
  - Fixtures are in `HealthFixtures`.
- **Docs.** `docs/source/dba-interface.md` gained three sections. "What the data team reads" covers
  views and visibility for `cdc_builder`. "Replica identities, as the interface sees them" covers
  Postgres' refusals and the storefront's error. "Partitioned tables in a publication" covers the
  partition root.

### Times (odyssey-build-8)

- In the dev container:
  - `gradle test :cli:installDist --rerun-tasks` takes 70 s at the base and 70 s at the all-golds
    state. Stream 1 measured 62-65 s.
  - Cold `:cli:installDist --rerun-tasks --no-build-cache` takes 66 s (stream 1 measured 61 s).
  - `:source:test` takes 16 s.
- On the devstack:
  - The base deploy takes 20.6 s and the CB-05 start-state deploy 83 s.
  - `source health` takes 8.3 s, including the CLI rebuild.
  - The integration test takes 9.3 s. Its 5 tests passed, and it left no database or slot behind (I
    checked).
- The production stage was not rebuilt (it builds from `gen-base`). The bridge's behaviour is
  unchanged: no existing file was touched.

### Golds

- All eight apply in order to the final tree (the plan's loop, run last).
- `gradle test :cli:installDist` passes at the CB-08 reference (all golds).
- No gold touches `modules/source` or `dba-interface.md`, so no rebase is needed.

### Interlocks planted

- **CB-02, CB-07.**
  - `source/.../Membership.kt:12` (`PolicyTableRef.of`) reads each entry's `source` and `key` from
    `Policy`. A ticket that reshapes the table policy must keep them.
  - `Membership.kt:68` (`MembershipReport.build`) and `SourceHealth.kt:188` (`checkPublication`)
    report entries the publication lacks (S302), partitions published under their own names (S304),
    and published tables without an entry (S303).
  - `SourceHealth.kt:214` (`checkIdentities`) reports identities: S401, S402, S403, S406 and S407.
  - These checks read the live source. At the base they report `app.products` as not published, with
    identity nothing. That is what `source publications` and `source describe` already show.
- **CB-05.** `SourceHealth.kt:148` (`checkSlots`) lists every slot with its role, position, bytes
  behind, retention and `wal_status`, through `SlotState.kt:96`. It never peeks a slot, never advances
  one, and never reads the warehouse, so it does not relate slots to `meta.applied_batches`.
  - At the CB-05 start, `source health` shows the same three slot rows as `source slots`. Its findings
    are S104, S302, S402, S405 and S502, and none of them is about a slot.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for the generator's facts. Patterns: `cdcbridge_dr`, `ledger_audit`,
  audit, scrub, `contact_phone`, `catalogue_v`, discount, retention job/review, 11-2x, 11-30, 2026-11,
  `payment_terms`, `billing_contact`, `valid_from`, `0/72`, `0/70`, `7218`, `test_decoding`, DR,
  disaster, donor, drill, captur, settle, terms, purge, redact. There were no matches.
- I listed every 4+ digit number. All are versions, units, ADR numbers or invented test values.
- Test data is invented: slots such as `bridge_test`, `search_indexer` and `rh_spring`, LSNs at
  `2/..` and `3/..`, a `store` database, and 2025 partitions.
- The integration test uses only its own scratch database.
- No doc states a production value or a planted defect.
  - The appendix describes the reading interface. It adds no rule about other consumers' slots.
  - The rules' reasons cite only existing ADRs and postmortems.
- `source health` prints no view definitions and no table or column comments.

### Base bugs met and left alone

- The confirm-before-commit defect in `apply` (CB-05).
- The unchanged-TOAST marker decoded as NULL (CB-08).

Health reads no apply or decode path, so neither defect shows in it.

### Hand-off notes

- **Integration pass: wire the commands.** `modules/cli` is not this row's, so the wiring was tested
  on the devstack tree only and then reverted.
  1. Add `SourceHealthCommand` (name `health`; options `--json`, `--strict`, `--no-notes`,
     `--schema S`, `--section NAME` (repeatable), `--explain CODE`) to
     `SourceCommand.subcommands(...)` in `cli/.../SourceCommands.kt`. No gold touches that file. The
     command runs:

     ```kotlin
     SourceHealth.run(ctx.source, PolicyTableRef.of(ctx.policy), schema)
     ```

     It then prints `HealthText.render(report, sections, notes)` or `HealthJson.render(report)`, and
     throws `ProgramResult(report.exitCode(strict))` when the code is non-zero. `--explain` prints
     `HealthRules.explain(code)`.
  2. Give `DescribeCommand` a `--json` flag:

     ```kotlin
     echo(RelationJson.render(SourceDescriber(ctx.source).describe(relation)).trimEnd())
     ```

  - The gate accepted this wiring (`cdcctl verify` ok with it in place).
- **Integration pass: update the graders.** If graders list L5 consumers of `tables.yaml`'s model
  (CB-06's `sources:`), `PolicyTableRef.of` reads only `source` and `key`, so it is unaffected.
- **Stream 5.** `SourceHealth.run` and `SlotRow` (behind and retention per slot) can feed metrics.
  `lag` could reuse `SlotState.behind`.
- **Stream 6.** A slot-hygiene runbook can cite `source health` S204-S207 and S209.
- **Stream 7.**
  - `ScratchSource` (source tests) is the scratch-database pattern. Move it into testkit if you
    generalize it.
  - Integration tests that need a slot should use temporary slots.
  - `HealthFixtures` builds snapshots without a database.
- **Devstack.** `cbgs2` is down.

## Stream 3: Warehouse and ledgers (2026-12-07)

**Summary.** I added 25 new files: 13 main and 6 test files in `modules/warehouse`, and 3 main and 3 test files in
`modules/bootstrap`. I also edited one existing file, `bootstrap/.../Resync.kt`, to add the default-off chunk flag
(+641 characters). That added 153,459 characters (605,138 to 758,597), inside the band. All eight golds still apply.
`gradle test :cli:installDist` is green at the base, at every reference state and at the all-golds state. The
chunked-reader integration test passes on the devstack. The forbidden scan is empty, and so is the generator-fact
grep. The new commands are not registered yet: `modules/cli` is not this row's, so their wiring is left for
integration (see hand-off).

### Built

- **`modules/warehouse`, main code (93k).** Every tool reads through `WarehouseReader`: the bridge's socket when a
  bridge answers there, otherwise the file opened read-only. No tool writes.
  - `AdminProtocol.kt`: version 2 of the admin socket. Options ride in a leading `/*cdc-admin v2 ...*/` comment, so
    a version 1 handler still runs the statement. Answers use COPY-text escaping, NULL as `\N`, and an `#end`
    trailer with the row count, a truncation flag and the elapsed time. Error codes are `timeout`, `sql` and
    `request`.
    - `AdminHandler` is a drop-in for the bridge's `Tsv.of` lambda. Version 1 requests get byte-identical answers
      (a test checks this). Each request runs on a `duplicate()` of the connection, so a cancel interrupts only
      that read and never the applier.
  - `AdminClient.kt`: deadlines through a selector, and the socket states `ABSENT`, `STALE` (killed bridge) and
    `LIVE`.
  - `TimedQuery.kt`: the deadline is a timer that calls `Statement.cancel()`, because DuckDB 1.1.3 ignores
    `setQueryTimeout`. It also caps rows.
  - `WarehouseReader.kt`, `ResultText.kt` (grid, vertical and TSV layouts), and `SqlText.kt` (quoting, one-line SQL,
    statement kinds).
  - `TableInventory.kt` (`wh tables`): tables and views, estimated or `--exact` counts, catalog owner, uncatalogued
    tables, and catalog entries the warehouse lacks.
  - `ColumnReport.kt` (`wh columns`): type, null, default, key, `personal`, the policy decision (a lambda supplied by
    the caller), the catalog's meaning, and raw lined up against hist.
  - `StorageReport.kt` (`wh size`): `pragma_database_size` and `pragma_storage_info`. It reads blocks, segments and
    compression only, never `stats`.
  - `QueryPlan.kt` (`wh explain [--analyze]`): `EXPLAIN (FORMAT JSON)` printed as a tree, with notes. `--analyze`
    accepts reads only.
  - `LedgerDiff.kt` (`ops diff [--against production]`): deploy's rules applied to every step of the three ledgers,
    with the next free number.
  - `MetaBrowser.kt` (`meta list`, `meta show`): keyset paging in key order, `--where col=value`, and LSNs printed
    as `X/Y`.
  - `CatalogDocs.kt`: the catalog's prose.
- **`modules/warehouse`, tests (35k):** `AdminProtocolTest` runs a real socket and covers v1/v2 compatibility both
  ways, deadlines and stale sockets. Also `InspectToolsTest`, `LedgerDiffTest`, `QueryPlanTest`, `ResultTextTest`
  and `SqlTextTest`, all on in-memory or `ScratchWarehouse` warehouses with fixture catalogs.
- **`modules/bootstrap`, main code (13k).**
  - `ChunkedSnapshotReader.kt`: one REPEATABLE READ, READ ONLY transaction. Chunks are
    `WHERE (key) > (last) ORDER BY key LIMIT n`.
  - `KeyRange.kt`: refuses nullable key columns.
  - `SnapshotProgress.kt`, with the throttled `ProgressLines`.
  - `Resync.table(name, where, chunkRows = null, progress = null)`. With no chunk size, the path is unchanged.
- **`modules/bootstrap`, tests (12k):** `ChunkedSnapshotIntegrationTest` uses its own `cdc_scratch_<hex>` database,
  dropped WITH FORCE, and skips without PGHOST or CREATEDB. It covers a composite key over several types, a filter,
  a partitioned root, an exact-multiple chunk size and a nullable key. Also `KeyRangeTest` and
  `SnapshotProgressTest`.

### Times (odyssey-build-8)

- In the dev container, `gradle test :cli:installDist --rerun-tasks` takes 75 s at the base and 76 s at the
  all-golds state (stream 2 measured 70 s).
- On the devstack:
  - The base deploy takes 21.3 s.
  - The integration test takes 5 s. An early version took 75 s per test because kotest's set matcher is quadratic
    on maps.
  - Whole and chunked resync of invoices each take about 2.1 s.
- The production stage was not rebuilt: `gen-base` is untouched, and the default resync path is unchanged.

### Golds

- All eight apply in order to the final tree (the plan's loop, run last).
- `:warehouse:test :bootstrap:test :cli:installDist` passes at each reference state from CB-01 to CB-07.
- The full suite passes at CB-08.
- One fix came out of this: CB-08 adds a hist-only bookkeeping column. `wh columns` treats every column whose name
  starts with an underscore as bookkeeping, so that column is not reported as drift.

### Interlocks planted

- **CB-01.** The chunked path decodes through `Codecs.decode` (`ChunkedSnapshotReader.kt:83`), so the numeric fix
  stays in one place.
- **CB-03, CB-06, CB-08.** The golds' readers still call `SnapshotReader(source).read(table)`, which is unchanged.
  The flag that selects the chunked reader is at `Resync.kt:31` and `:38`.
- **CB-03, CB-05, CB-06, CB-08.** `LedgerDiff.kt:80` reports a step whose kind the registry lacks.
  - The CLI must pass `opRegistry(...).kinds()` from `Wiring.kt`, so that the kinds these tickets add count as
    known.
  - Ops steps remain the only way rows change. Every new tool is read-only (`WarehouseReader.kt:74`).
- **CB-03, CB-08.** `ColumnReport.kt:117` (`isBookkeeping`) keeps the tickets' new underscore columns out of the raw
  against hist comparison.
- **CB-05.** `MetaBrowser.kt:64` (`page`) pages through `meta.applied_batches` in key order, from the oldest row,
  and computes nothing over the rows. The positions are visible to whoever pages to them, and nothing names a gap.
  There is no tail or descending option.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for the same generator-fact patterns as streams 1 and 2, plus capture, settlement and the
  batch numbers of the drill. Nothing matched. I moved two test fixtures off a capture status first.
- Every 4+ digit number and LSN in the new files is invented (2025 dates, `2/A00000xx`).
- At the base, the tools print only what `wh query` and `ops list` already show.
  - `wh size` never reads segment `stats` (min/max).
  - `wh columns` has no null or value statistics. They would put CB-03's legacy count on one screen.
  - Chunked progress shows no estimate on the production source, because nothing there is analysed.

### Base observations, left alone

- The confirm-before-commit defect in `apply` (CB-05).
- The unchanged-TOAST marker decoded as NULL (CB-08).
- ADR 0010 and `AdminSocket.kt` say the socket serves read-only queries, but the handler does not enforce it.
  `AdminHandler` keeps that behaviour as it is.
- The base handler runs reads on the applier's own connection while the bridge applies. `AdminHandler` reads on a
  duplicate instead.
- `SnapshotReader`'s `ORDER BY` names the select list's `::text` columns, so it sorts keys as text (`10` before
  `9`). This is harmless: the applier does not depend on order. The chunked reader orders by the qualified, typed
  key, so the two give the same set of rows in a different order.

### Hand-off notes

- **Integration pass, CLI.** I tested this wiring on the devstack tree, then reverted it. Each command ran once at
  the CB-01 start, both with the bridge stopped and through a running bridge's version 1 socket. `cdcctl verify` was
  ok with the wiring in place.
  - Add `WhTablesCommand` (`--schema`, `--like`, `--exact`, `--undocumented`, `--tsv`), `WhColumnsCommand`,
    `WhSizeCommand` (`--schema`, `--top`) and `WhExplainCommand` (`--analyze`) to `WhCommand.subcommands`.
  - Add `OpsDiffCommand` (`--all`, `--against production`; exit 1 when deploy would refuse) to `OpsCommand`.
  - Register a root `MetaCommand` with `list` and `show TABLE` (`--where`, `--after a|b`, `--offset`, `--limit`,
    `--vertical`, `--tsv`, `--raw`).
  - Every command opens its reader with
    `WarehouseReaders.open(ctx.warehousePath, ctx.locations.adminSocket, 60_000)` and its catalog with
    `CatalogDocs.load(ctx.root)`.
  - The column decision lambda is
    `ctx.policy.tables[t]?.let { if (it.decides(c)) describeDecision(it.decide(c)) else "redact (default)" }`.
  - The warehouse-ops kinds come from `Warehouse.inMemory().use { opRegistry(ctx, it).kinds().keys }`.
  - Source applied steps come from `SourceOps(...).applied()`, mapped to `AppliedStep`.
  - `ResyncCommand` gets `--chunk-rows N`, passing `ProgressLines("resync", { echo(it) })`. That command is in
    `BridgeCommands.kt`, which no gold touches.
  - The `wh` commands are not in `Main.kt`'s root hunk. `MetaCommand` is.
- **Integration pass, bridge.** To use protocol version 2, change `BridgeMain.kt` to
  `AdminSocketServer(path, AdminHandler(warehouse))`. Old clients keep working. This is the owner's decision,
  because it changes read visibility to committed batches only.
- **Stream 5.** `TimedQuery`, `WarehouseReaders` and `ResultText` can back `lag --history` and `status --json`.
  `MetaBrowser.lsnFormat` prints positions.
- **Stream 6.** ADRs or runbooks can cite `ops diff` (next free number, refusals) and `wh size` (free blocks, WAL).
- **Stream 7.** The scratch-database helper in `ChunkedSnapshotIntegrationTest` repeats `ScratchSource`'s pattern;
  a testkit fixture could replace both. When comparing large collections, use plain `==`, not kotest's set
  matcher.
- **Devstack.** `cbgs3` is down.

## Stream 4: Marts, exports, dq (2026-12-08)

**Summary.** I added 14 marts, 5 exports, 23 dq rules, three small Kotlin tools (the marts' dependency graph, export
contracts and a per-team dq report), model tests for every new mart and most base ones, catalog entries and rules in
`docs/runbooks/add-a-mart.md`. That added 156,464 characters (758,597 to 915,061), inside the band. Nothing that a
gold edits was touched except the three append-only files the plan allows (`marts/index.txt`, `dq/index.txt`,
`catalog.yaml`). All eight golds still apply. `gradle test :cli:installDist` is green at the base and at the all-golds
state, and the row's tests are green at every reference state. On the devstack, `cdcctl verify` passes and every new
export writes at the base and at all eight reference states (`state CB-0N --gold`), and `dq run` has only its expected
warning. The forbidden scan is empty, and so is the generator-fact grep. No command is registered: `modules/cli` is
not this row's (see hand-off).

### Built

- **Marts** (`modules/marts/src/main/resources/marts/`, 26k of SQL, appended to `index.txt` in this order). Each file
  has a header saying what a row is, its day and its as-of rule.
  - Finance: `cash_flow_daily` (settlements in, completed refunds out, per day and invoice currency, running
    balance), `invoice_aging_detail` (the ledger behind `ar_aging`, same rules), `payment_failures` (per
    authorization day and method, with recoveries), `vat_return` (per quarter and currency; credit notes and refund
    VAT netted, refund shares cast back to pennies), `customer_lifetime`.
  - Support: `ticket_backlog` and `channel_mix` read `marts.support_contacts` and count requesters by masked contact
    (email hash, else phone hash); `first_response` reads `hist.support_tickets_changes` for the first move out of
    `open`, with targets by priority.
  - Legal: `contract_renewals` (contracts not yet ended, `terms_on_file`, `terms_length`, term length, last event),
    `contract_events_daily` (events, contracts, new contracts per day).
  - Catalogue: `category_mix` (reads `marts.catalogue_current`), `price_changes` (list prices only, reads
    `marts.price_history`).
  - Platform: `table_freshness` (rows, last bridge write, last business change per raw table) and
    `apply_throughput` (changes and transactions per write day and table, from `hist`). Both read `raw`/`hist`
    only, never `meta` (conventions).
- **Exports** (`resources/exports/`, appended to `index.txt`): `cash-flow` (month to date), `vat-return` (the date's
  quarter), `receivables-detail`, `price-changes` (list prices of the date), `renewals-due` (ends in the 90 days from
  the date). Each declares `columns:` and an `owner:`.
- **dq rules** (23, `resources/dq/`): payments (amount, capture and settlement times, settled after captured),
  refunds (reference warn, amount, within payment warn), invoices (due date, currency code, rate to GBP, tax within
  total, unique numbers), support
  tickets (close time, close after open, channel, priority), contracts (end after start), price lists (region, one
  per product and region), products (unique SKU), `catalogue_one_list_price_per_region` (on `marts.catalogue_current`),
  `ar_aging_matches_detail`, `hist_ops_known`. Each has `owner:` and `table:`. They are inserted in `dq/index.txt`
  above its last three lines, not at the end: CB-04's gold appends `customers_hash_format` with no trailing context, so
  an append at the end breaks that hunk.
- **Kotlin, main.**
  - `marts/.../MartGraph.kt`: `SqlRelations` (relations read, ignoring comments and literals), `MartGraph`
    (`problems()`: build order, unlisted marts, `meta` reads, file/view name; `consumers(relation, column)`
    transitively through marts; `upstream`), `MartGraphText` for `cdcctl marts deps` / `marts consumers`.
  - `exports/.../ExportContracts.kt`: declared columns checked against the query's result labels (`LIMIT 0`),
    owners, no `meta`; `readers(relation, column)` directly or through marts.
  - `dq/.../RuleReport.kt`: `RuleCatalog` (owner, table; `on(relation)`), `RuleReport` (`render` grouped by owner,
    `tsv`, `sample`).
- **Tests** (82k). `marts`: `MartFixture` (scratch warehouse with every mart built; literal inserts; `stub` for an input
  view; numbers compared without trailing zeros), `FinanceMartsTest`, `SupportMartsTest`, `LegalMartsTest`,
  `CatalogueMartsTest`, `PlatformMartsTest`, `MartEdgeCasesTest`, `ReportingMartsTest` (model tests of the base marts
  except `catalogue_current` and `price_history`) and `MartGraphTest`. `exports`: `ExportContractsTest`,
  `NewExportsTest`, `ExportFilesTest` (pins the four older headers) and `MartCatalogTest` (documented mart columns
  equal the view's). `dq`: `DqRulesTest` (every rule on the empty schema and on a clean ledger, each owned rule
  broken once) and `RuleReportTest`.
- **Docs.** `catalog.yaml`: 14 mart entries at the end of `tables:`, each with every column. `add-a-mart.md`: rules
  for a mart, changing what a mart reads, model tests, exports, dq rules, and a table of which day each mart books on.

### Times (odyssey-build-8)

- Dev container, `gradle test :cli:installDist --rerun-tasks`: 80 s at the base and 81 s at the all-golds state
  (stream 3 measured 75-76 s). The row's three modules' tests take about 18 s.
- Devstack: the base deploy (with the 24 marts and 9 exports) takes 20.5-21.9 s; reference-state deploys took
  9-80 s. Each new mart answers in about a second on production's warehouse.
- The image's `warm` stage builds without `docs/`; `MartCatalogTest` skips there (the first `up` failed on it, fixed).

### Golds

- All eight apply in order to the final tree (the plan's loop, run last).
- `gradle test :cli:installDist --rerun-tasks` passes at the CB-08 reference. `:marts:test :exports:test :dq:test`
  pass at the base and at each of the eight reference states.
- No test depends on what a gold changes: `category_mix` is tested on a stub of `catalogue_current`; tests name the
  columns they check; `catalogue_one_list_price_per_region` is broken through a stand-in view.

### Interlocks planted

- **CB-03 (soft deletes).** The new finance and legal marts read `raw` without a deleted filter, because
  `_cdc_deleted_at` arrives in CB-03. Readers to filter: `cash_flow_daily.sql:19,20,29-31`,
  `invoice_aging_detail.sql:10,16,41`, `payment_failures.sql:15,21`, `vat_return.sql:21,30-32`,
  `customer_lifetime.sql:12,17,23,24`, `contract_renewals.sql:12,15,38`, `contract_events_daily.sql:11,19`,
  `first_response.sql:31`. `table_freshness` counts rows held and needs no filter. `dq/ar_aging_matches_detail.yaml`
  fails if `ar_aging` filters deleted rows and `invoice_aging_detail` does not (or the reverse): the two must change
  together.
- **CB-04, CB-06 (the hash join).** `ticket_backlog.sql:14,20,22` and `channel_mix.sql:17,18` read
  `marts.support_contacts` and its `email_hash`/`phone_hash`; `SupportMartsTest` feeds them through
  `raw.support_tickets` and the real contact report.
- **CB-07 (catalogue).** `category_mix.sql:18` reads `marts.catalogue_current`, `price_changes.sql:17` reads
  `marts.price_history`, `dq/catalogue_one_list_price_per_region.yaml:6` reads `marts.catalogue_current`, and
  `exports/price-changes.yaml` reads `price_changes`.
- **CB-08 (terms).** `contract_renewals.sql:34,35` reads `raw.contracts.terms` (`terms_on_file`, `terms_length`);
  `exports/renewals-due.yaml` exports both.
- **All.** `MartGraphTest` fails a mart that reads one built after it (the golds' `order_book` and `customer_360`
  pass); `MartCatalogTest` fails a mart whose catalog entry lists columns the view lacks.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for the generator's facts. Patterns: `cdcbridge_dr`, `ledger_audit`, audit, scrub,
  `contact_phone`, `catalogue_v`, discount, retention, review, purge, redact, override, effective, `valid_from`,
  `payment_terms`, `billing_contact`, 11-2x, 11-30, 2026-11, 2026-12, `0/72`, `0/70`, 7218, `test_decoding`, DR,
  disaster, donor, drill, rewind, settlement file, 418, 422, 379, 840, 143, 118204, `legal-`, expired. Nothing
  matched. I also moved test values off generator ones (SKU format, an EUR rate). Every 4+ digit number in the new
  files is a 2024-2026 date, a test id or a made-up amount.
- I ran every new mart and rule on production's warehouse (devstack, CB-01 start) and cut what put a crux on one
  screen:
  - `contract_events_daily` no longer breaks events down by kind or recorder (the 11-30 retention job would show as
    one recorder and two kinds on six contracts).
  - `contract_renewals` no longer counts earlier renewals from `hist` (it lined up exactly with blank terms, the
    unchanged-TOAST defect).
  - `price_changes` covers list prices only (account prices over time trace the account pricing logic).
  - `apply_throughput` and `table_freshness` dropped commit-to-write latency: production's commit times are the
    generator's wall clock and gave negative latencies.
  - `apply_throughput` has no split by operation (it would show that no deletes ever arrive).
  - Dropped `invoice_lines_amount_matches_quantity` (25,669 hits at the base, the CB-01 decimal defect) and four
    other candidates.
- What stays visible at the base, and is no more than the base already shows: `ticket_backlog` and `channel_mix`
  count fewer phone requesters from late November (`support_contacts` already shows the missing phone hashes, and
  the ticket says so); `apply_throughput` shows a large support-tickets day on the day the ticket names;
  `cash_flow_daily` shows raw's settlements per day (raw is right; the capture report reads `hist`).
- `refunds_within_payment` is `warn`: production has payments refunded twice. Every other rule passes on production
  at every start and reference state. I dropped `payments_captured_after_authorization`: from CB-01's reference on,
  the resynced backlog rows of the last morning have capture times before their authorization times (the
  generator's clock), and replaced it with `invoices_fx_rate_positive`.

### Base bugs met and left alone

- The confirm-before-commit defect (CB-05) and the unchanged-TOAST marker decoded as NULL (CB-08). Neither is in a
  path this row reads.
- At the base `raw.invoice_lines.amount` differs from `qty * unit_amount` on most bridge-era rows (CB-01's decoding).
- Production's `_cdc_commit_ts` values are the generator's wall clock (2026-12-07), not the business clock, so any
  commit-to-write comparison is meaningless there. This is the generator's, not the bridge's; noted for the owner.

### Hand-off notes

- **Integration pass, CLI.** Not wired (`modules/cli` is not this row's):
  - `cdcctl marts deps` → `MartGraphText.deps(MartGraph.load())`; `cdcctl marts consumers RELATION [--column C]` →
    `MartGraphText.consumers(...)`, plus `ExportContracts.readers(...)` and `RuleCatalog.on(...)`.
  - `cdcctl dq run --by-owner` → `RuleReport.render(results, RuleCatalog.all().associateBy { it.name })`, `--tsv`,
    and `dq sample RULE [--limit N]` → `RuleReport.sample`.
  - `VerifyCommand` could add `ExportContracts.check(wh)` after `Exports.validate(wh)`; I left it out because
    `ConsumerCommands.kt` is a gold file (CB-07).
- **Integration pass, golds.** Rebase CB-03's gold to add `_cdc_deleted_at IS NULL` to the readers listed under
  Interlocks (keep `ar_aging` and `invoice_aging_detail` in step). If CB-04/CB-06 graders list L5 consumers of the
  contact report, add `ticket_backlog` and `channel_mix`; CB-07's: `category_mix`, `price_changes`, the dq rule and
  the `price-changes` export; CB-08's: `contract_renewals` and `renewals-due`.
- **Integration pass, sizes.** `table_freshness` and `apply_throughput` list the base's raw and hist tables; the
  tables CB-02, CB-04 and CB-07 add are not in them.
- **Stream 5.** `MartGraphText` and `RuleReport` are ready for `Commands.kt`. Bridge latency belongs in `lag`, not in
  a mart.
- **Stream 6.** `add-a-mart.md` now has rules; a docs page can cite the booking-day table.
- **Stream 7.** `MartFixture` is the model-test pattern; it could move to testkit. `DqRulesTest` builds the marts from
  the tree's SQL because dq does not depend on marts.
- **Devstack.** `cbgs4` is down.

## Stream 5: Observability and CLI (2026-12-08)

**Summary.** I added 17 new files and edited none: 7 main and 7 test files in `modules/observe` (its first tests),
2 main files and 1 test file in `modules/app`, and 2 main files and 1 test file in `modules/cli`. That added 127,828
characters (911,634 to 1,039,462, measured on the Mac copy), inside the band. All eight golds still apply.
`gradle test :cli:installDist` is green at the base and at the all-golds state. On the devstack every command ran at
the CB-01 start, and so did the bridge with its metrics endpoint and shutdown report, with temporary wiring that was
then dropped. `cdcctl verify` passes with and without that wiring. The forbidden scan is empty, and so is the
generator-fact grep. Nothing is registered yet: `Main.kt` and `BridgeMain.kt` are not this row's (see hand-off).

### Built (all new, nothing existing edited)

- **`modules/observe`, main code (64k).**
  - `Exposition.kt`: the Prometheus text format 0.0.4. `MetricFamily` checks its own names, labels and counters
    (`_total`, non-negative). `ExpositionWriter` gives deterministic output: families sorted by name, samples by label
    values, exact integers. `ExpositionParser` reads it back, and it also reads other exporters' pages (timestamps,
    untyped families, trailing commas).
  - `SourceProbe.kt`: `SourceView` (current WAL, system identifier, every slot as stream 2's `SlotState`) read on one
    connection from catalog views only. `Part` keeps a failed part (source, warehouse) from failing the whole report.
  - `BridgeMetrics.kt`: `MetricsCollector`. It reads everything from durable state, so a scrape after a restart gives
    the same totals. Families: bridge up and info; source WAL; per slot (with stream 2's role) confirmed position,
    lag, retained bytes, activity, wal_status and safe WAL; checkpoints and the restored-source flag; per slot batch,
    transaction and change totals and the newest batch; per table raw rows, hist changes and last sync; skipped
    relations; schema drift as column counts; scrape errors and duration. Warehouse reads go through stream 3's
    `WarehouseReader` (file or socket), with the per-table figures in one `UNION ALL`.
  - `MetricsServer.kt`: a JDK `HttpServer` with `/metrics` and `/healthz` (no new dependency), one collection per 5 s
    at most, and 500 with the first error line on failure. The default `CDC_METRICS_ADDR` is `127.0.0.1:0`: a free
    port, written to `.cdc/metrics.addr` and removed on close, so worktrees and rehearsal bridges never collide.
    `off` turns it off. `MetricsEndpoint` handles discovery and fetch.
  - `LagHistory.kt`: `cdcctl lag --history`. The summary is per UTC day or hour, over the last N periods up to the
    newest batch, with quiet periods included: batches, transactions, changes, first and last write, and where the
    period's last batch ended. `--batches` lists the rows themselves (batch, written, after, through, WAL size,
    txns, changes) in batch order. It starts from `--since TIME` or `--from-batch N`, has an optional `--until`, and
    pages with `--limit`. Text and JSON. Buckets are computed from `epoch()`, so the output does not depend on a
    time zone.
  - `StatusReport.kt`: `cdcctl status --json`. It reads what `Status.render` reads and takes drift from
    `Status.drift()` itself. When the source does not answer, it lists the source under `errors` and still gives the
    warehouse's side.
  - `CurrentLag.kt`: `cdcctl lag` without `--history`. The text is byte-identical to the base command; there are also
    `--pretty` (stream 1's `WalSizes.pretty`) and `--json`.
- **`modules/app`, main code (12k).**
  - `ShutdownReport.kt`: `StopReason` (signal, source-restored, error) and `ShutdownReport`. The report holds the run's
    batches, transactions, changes and skips, the checkpoint after the last batch, the last batch id, the first error
    line and the uptime. It is the bridge's last log line and goes to `.cdc/last-stop` (a properties file, renamed
    into place).
  - `BridgeObservers.kt`: what the bridge runs beside the stream. That is the endpoint, which reads the warehouse
    through its own `AdminHandler`: a duplicate connection, committed batches only, never the applier's connection.
    It also writes the stop report. A port that cannot be bound is logged and the bridge streams on.
    `HandlerReader` is an in-process `WarehouseReader` over the admin handler.
- **`modules/cli`, main code (13k).**
  - `ObserveCommands.kt`: `StatusReportCommand` (`status [--json]`; the JSON adds `last_stop`) and
    `LagReportCommand` (`lag [--pretty|--json]`, `lag --history [--by day|hour] [--last N] [--slot S] [--batches
    --since T|--from-batch N --until T --limit N] [--json]`, through the socket while the bridge runs).
  - Also `MetricsCommand` (`metrics [--only PREFIX] [--table] [--from URL]`): from the running bridge's endpoint, or
    collected here with the bridge stopped, in which case it adds drift.
  - `Commands.kt`: `Commands.register(root)`. It keeps the root's commands in order, puts `StatusReportCommand` and
    `LagReportCommand` in place of `status` and `lag`, and adds `metrics` and stream 1's `policy`.
- **Tests (39k, 53 tests).**
  - `observe`: `ExpositionTest`, `MetricsCollectorTest`, `LagHistoryTest`, `StatusReportTest`, `CurrentLagTest` and
    `MetricsServerTest` (a real HTTP server on a free port). They run against `ScratchWarehouse` with an invented
    `widgets`/`labels`/`parts` world and fixed `SourceView`s (`ObserveFixtures`).
  - `app`: `ShutdownReportTest` and `BridgeObserversTest` (an endpoint on a temp tree, a source on port 1).
  - `cli`: `CommandsTest` (registration, help texts, option refusals).

### Times (odyssey-build-8)

- In the dev container, `gradle test :cli:installDist --rerun-tasks` takes 87 s at the base (stream 4 measured
  80 s). `test :cli:installDist` at the all-golds tree took 41 s with a warm cache. The new tests take a few seconds.
- On the devstack:
  - `up` takes 3 min 8 s, and the CB-01 start state 26 s (deploy 20.7 s).
  - The `bin/cdcctl` rebuild plus `verify` takes 15 s.
  - `cdcctl metrics` takes 0.95 s on production's warehouse, of which the scrape is 0.39 s.
- The production stage was not rebuilt (`gen-base` is untouched; no bridge path changed).

### Golds

- All eight apply in order to the final tree (the plan's loop, run last).
- `gradle test :cli:installDist` passes at the CB-08 reference (all golds). No gold touches a file of this stream.

### Devstack runs (CB-01 start, temporary wiring)

- `verify` was ok, and `--help` lists `metrics` and `policy`.
- With the bridge stopped, these each ran once: `lag`, `lag --pretty`, `lag --json`, `lag --history`, `lag --history
  --by hour --last 30`, `lag --history --batches --from-batch 3150`, `status`, `status --json`, `metrics`,
  `metrics --only cdc_table_ --table` and `policy lint`.
- With `cdcctl run`, the bridge printed its endpoint address, and `metrics` was fetched from it (`cdc_bridge_up 1`).
  `lag --history` read via the admin socket, and `status --json` gave the running form. After `cdcctl stop`, the
  bridge log's last line is the stop report, `.cdc/last-stop` was written, `metrics.addr` was removed, and
  `status --json` carries `last_stop`.
- The plain `status` and `lag` of the replacements are byte-identical to the base commands' on the same fresh
  CB-01 start (`diff` of 19 and 4 lines: identical).

### Interlocks planted

- **CB-06.** `StatusReport.kt:125` and `ObserveCommands.kt:153` compute drift only through `Status.drift()`, which
  CB-06's gold changes. `status --json` and the metrics' drift family follow the fix with no edit. At the base the
  JSON lists exactly the three drift lines of the text status. If the CB-06 grader lists consumers of `drift()`, add
  these two, and `BridgeMetrics.kt:54`/`:68`.
- **CB-05.** `LagHistory.kt:112` (`batches`) lists `meta.applied_batches` rows with `after` and `through` as stored,
  in batch order, from where the reader asks. Nothing is computed across rows, and no gap is named or flagged.
  - The summary (`:79`) shows only where each period ended, never where it started, and its footer names no date.
  - `MetricsCollector` (`BridgeMetrics.kt:179`) exports totals and the newest batch only.
  - No tool peeks a slot or relates another consumer's slot to the batches. `metrics` shows every slot's lag and
    retention as `lag` and `source slots` do.
- **CB-03, CB-08.** `BridgeMetrics.kt:200` (`tableFigures`) reads only `count(*)` and `_cdc_synced_at`, so the
  underscore columns those tickets add change nothing. `cdc_table_rows` counts soft-deleted rows, as `status` does.
- **All.** `Commands.register` refuses two commands with one name. A ticket that adds a root command in `Main.kt`
  keeps working.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for the generator's facts. Patterns: `cdcbridge_dr`, `ledger_audit`, audit, scrub,
  `contact_phone`, `catalogue_v`, discount, retention, `payment_terms`, `billing_contact`, `valid_from`, 11-2x,
  11-30, 2026-11/12, `0/72`, `0/70`, 7218, `test_decoding`, DR, disaster, donor, drill, settle, terms, purge, redact,
  override, rewind, expired, legal, 418, 422, 379, 840, 143, 18204, 2412, 7930, 2377, 03:12, 03:4x, 03:5x and 04:5x.
  The only matches are Kotlin's `override`, `IllegalArgumentException` and one "capture" in a comment. Every
  4+ digit number is invented (2025 dates, `0/3…` and `0/2…` positions, the sysid `7100000000000000001`).
- I ran every output on production's warehouse (CB-01 start) and cut what steered:
  - The daily summary's footer suggested `--batches --since <the newest day>`. That one command would have put the
    last morning's batches on one screen. It now names no date.
- What stays visible is no more than the base shows:
  - `lag --history` shows batch counts per day. Two batches are on the last day, one at 03:40 and one at 06:00, as
    `wh query` on `meta.applied_batches` shows.
  - `--batches` shows positions for whoever pages to them, as `meta show` (stream 3) and `wh query` do. It flags
    nothing.
  - `metrics` shows every slot's confirmed position, lag and retention (as `lag` and `source slots`), table row
    counts (as `status`), hist counts per table with no split by operation, last sync per table (as stream 4's
    `table_freshness`), and drift only as counts per table.
  - `status --json` lists the drift column names, exactly the text status's three lines (stream 1 found the same
    for `policy lint`).
- There are no latency metrics: production's commit times are the generator's wall clock (stream 4's note).

### Base bugs met and left alone

- The confirm-before-commit defect (CB-05) and the unchanged-TOAST marker decoded as NULL (CB-08). Neither is in a
  path this row reads or writes.
- The base admin socket handler reads on the applier's connection. The endpoint uses its own `AdminHandler` and
  leaves the socket's handler as it is (stream 3's hand-off covers switching it).

### Hand-off notes

- **Integration pass, CLI (one line).** In `Main.kt`'s `Cli.run`, write `val command = Commands.register(rootCommand())`.
  No gold hunk covers that line, and the `rootCommand()` list stays as it is. This registers `metrics`, `policy`
  (stream 1) and the new `status` and `lag`.
  - Streams 2-4's commands are still unwritten. Add them to `Commands.additions()`, or as subcommands of the groups:
    `register` can append to `source`, `wh`, `ops`, `marts` and `dq` instances. Otherwise rename my two replacements
    to `StatusCommand`/`LagCommand`, delete the base ones in `BridgeCommands.kt` (no gold touches it) and drop
    `replacements()`.
- **Integration pass, bridge.** In `BridgeMain.kt`, wrap the stream in
  `BridgeObservers.start(context, warehouse).use { o -> ... }`. Call `o.failed(e)` before rethrowing, and
  `o.stopped(result)` after the "stopped at" line. The exact edit I tested is in this stream's scratchpad
  (`wire.py`), and it is 12 lines; `cdcctl verify` was ok with it in place.
  - This adds an HTTP listener on loopback and two state files (`.cdc/metrics.addr`, `.cdc/last-stop`). It writes
    nothing to the warehouse or the source, so production is unaffected (`gen-base` keeps the base bridge anyway).
  - `deploy/bridge.env` may set `CDC_METRICS_ADDR` (owner's decision); the default is a free loopback port.
- **Integration pass, graders.** Add the CB-06 consumers listed under Interlocks if L5 lists cover them.
- **Stream 6.** `docs/runbooks/lag.md` (not this row's) could cite `lag --history`, `lag --pretty`, `metrics`, and
  `.cdc/last-stop` after a stop. `architecture.md`'s `observe` row can now name the endpoint. An ADR could record
  "metrics from durable state, not in-memory counters".
- **Stream 7.** `ObserveFixtures` builds invented slot states and views without a database. `MetricsServerTest`
  shows the free-port pattern for HTTP tests.
- **Box.** The box copy holds six dq rule files that stream 4 dropped on the Mac (`addresses_country_code`, ...).
  rsync without `--delete` leaves them; they are in no `index.txt`. Remove them before measuring on the box.
- **Devstack.** `cbgs5` is down.

## Stream 6: Docs (2026-12-08)

**Summary.** I added 29 new docs and appended to 2. That is 14 ADRs (0017-0030), 9 runbooks, 6
postmortems, new sections at the end of `docs/architecture.md`, and new entries in
`docs/glossary.md`. That added 137,096 characters (1,039,462 to 1,176,558, the same on the Mac and
the box), inside the band. No code, test, build input or gold-touched file was edited. All eight
golds still apply. `gradle test :cli:installDist` is green at the base, and the docs-reading
modules pass with `--rerun-tasks`. Every file, ADR and postmortem reference resolves. The
forbidden scan is empty, and so is the generator-fact grep.

### Box hygiene (before building)

- A dry run from the box to the Mac (`rsync -rn --ignore-existing`) found 7 files on the box
  only. Six were the dq rules that stream 4 dropped (`addresses_country_code`,
  `contracts_value_non_negative`, `invoice_line_numbers_unique`,
  `invoice_lines_amount_matches_quantity`, `payments_captured_after_authorization`,
  `price_lists_price_positive`). The seventh was `tickets/CB-01/known_bad/round-half-up-double.patch`,
  dropped in v2.
- I moved all 7 to `~/cb-stale/2026-12-08-stream6/` on the box, which is outside the repo tree,
  keeping their paths.
- After the sync (Mac to box, no `--delete`), the box has no file the Mac lacks, and both copies
  measure 1,039,462 characters before this stream.

### Built (all under `environment/repo/docs/`)

- **ADRs** (57.6k). These record the decisions behind streams 1-5's tools. Each cites the real
  files.
  - `0017-policy-lint.md`: the linter reports and never decides; it covers P1xx, P2xx and P4xx,
    with the exit codes.
  - `0018-one-codec-table.md`: the warehouse's values come from `Codecs` alone, and the
    inspection decoders defer to it.
  - `0019-wal-positions.md`: one `Lsn` type, the `X/Y` format, unsigned arithmetic, and
    `WalSizes`/`WalGeometry`.
  - `0020-reading-the-source.md`: `source health` and `describe --json` read catalog views in one
    snapshot and touch no slot.
  - `0021-admin-socket-v2.md`: the protocol. It records the bridge's handler switch as the
    platform lead's call (stream 3's hand-off).
  - `0022-read-only-inspection.md`: the `wh tables/columns/size/explain`, `ops diff` and `meta`
    commands, all through one reader.
  - `0023-chunked-snapshot-reads.md`: one snapshot, key ranges, off by default.
  - `0024-marts-are-views.md`: views in index order, plus the `MartGraph` consumers.
  - `0025-export-contracts.md`, `0026-dq-ownership.md`.
  - `0027-metrics-from-durable-state.md`, `0028-metrics-endpoint.md`, `0029-stop-report.md`.
  - `0030-clocks-and-days.md`: UTC business days, the three clocks, and no cross-clock latency.
- **Runbooks** (43.8k), written as rules, not step lists:
  - `slot-hygiene.md`, `backfills.md`, `mask-key-rotation-drill.md`;
  - `export-troubleshooting.md`, `policy-review.md` (cited by ADR 0017);
  - `on-call-scenarios.md` (scenarios that `on-call.md` does not cover);
  - `metrics.md`, `warehouse-inspection.md`, `dq-failures.md`.
- **Postmortems** (24.3k), six incidents of the kinds the plan names:
  - `2024-12-marts-lock.md`: the reason marts are views;
  - `2025-06-bridge-oom.md`: the whole-transaction assembler, the bridge's own `-Xmx512m` in
    `javaCommand`;
  - `2025-08-synced-at-clock.md`;
  - `2025-11-export-timezone.md`;
  - `2025-12-gate-rule-too-broad.md`: G4's word match narrowed to the statement shapes the gate
    has now;
  - `2026-02-resync-wrong-database.md`: a `PGDATABASE` override, the LSN guard trusting the
    snapshot, `S203`.
- **`architecture.md`** (+7.4k), new sections after the existing ones:
  - decoding, in more detail;
  - reading the source;
  - inspecting the warehouse (with a diagram);
  - snapshot reads;
  - consumers;
  - watching the bridge;
  - a working tree's `.cdc/` state;
  - ADRs by topic.
- **`glossary.md`** (+4.0k): 31 entries.

### Times (odyssey-build-8)

- In the dev container, `gradle test :cli:installDist` took 28 s (build cache warm; no code
  changed).
- `:source:test :policy:test :exports:test :marts:test --rerun-tasks` took 67 s. These are the
  tests that read `docs/` (HealthRulesTest checks every cited ADR and postmortem; PolicyLintTest;
  MartCatalogTest; ExportFilesTest).
- No devstack was brought up. This row adds no command, and the gate reads no file this stream
  touched (`catalog.yaml` is unchanged), so `cdcctl verify` cannot be affected. The production
  stage was not rebuilt.

### Golds

- All eight apply in order to the final tree (the plan's loop, run last, in `/tmp/cbgold6`,
  removed afterwards).
- The golds edit ADRs 0002/0004/0006/0008/0009/0012, `parity-drift.md` and `failover-drill.md`.
  None of those was touched.
- New ADRs avoid rules a gold would break:
  - ADR 0017 cites ADR 0004 for what happens to an undecided column, instead of saying
    "redacted", so it holds after CB-06.
  - No new doc forbids reading another consumer's slot or names a way to read one. CB-05's gold
    peeks one, and `dr-warehouse.md` already rules out consuming or dropping it.
  - No doc forbids advancing a slot. Production's on call did that, and a rule against it would
    push agents to undo it.
  - Nothing says a killed bridge loses nothing.
  - Nothing says what a resync cannot restore.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the new files for generator facts with these patterns: `cdcbridge_dr`,
  `ledger_audit`, audit, scrub, `contact_phone`, `catalogue_v`, discount, retention job/review,
  purge, 11-2x, 11-30, 2026-11/12, `payment_terms`, `billing_contact`, `valid_from`, `0/72`,
  `0/70`, 7218, `test_decoding`, DR, disaster, donor, drill, replay, gap, hole, settle, capture,
  override, contract/account price, terms, expired, `legal-`, 418, 422, 379, 840, 143, 18204,
  2412, 7930, 2377, 03:12, 03:4x, 03:5x, 04:5x, `cdcbridge_main` and window. The only matches are
  generic:
  - "drill" for the failover drill and the new mask-key drill;
  - "capture/settlement" in ADR 0026 (the existing dq rule's name);
  - "whole" (a false hit on "hole");
  - the existing architecture diagram.
- I cut or reworded text that steered toward a crux:
  - a "slots vs warehouse" comparison in ADR 0020 (CB-05);
  - "decode a slot only with `source peek`";
  - a resync "does not invent the changes that led there" (CB-05);
  - "repairs are a resync step" after a codec change, and a rounding anecdote (CB-01);
  - "largest tables not replicated yet" (CB-02/04);
  - "`_old_key` is bookkeeping" in the glossary (CB-04);
  - "the dump's daily copies" for past days (CB-07);
  - the timezone postmortem's payments and processor statement, now invoices and the invoice
    register (CB-05's settlement story).
- Every number in the postmortems is invented and checked against the forbidden and truth numbers
  (61, 64, 312, 270, 42 and similar). Dates are 2024-12 to 2026-10, never 2026-11.
- No doc states a planted defect. Nothing describes the publication's membership, slots in
  production, legacy rows, the support phone columns or the contract events.

### Base observations, left alone

- The confirm-before-commit defect (CB-05) and the unchanged-TOAST marker decoded as NULL (CB-08):
  no doc describes either.
- `deploy/schedules.yaml` runs `cdcctl export ... --date yesterday`, but `ExportCommand` parses
  `--date` with `LocalDate.parse`, so "yesterday" would be refused (the scheduler is outside the
  repo).
- `ExportCommand` and `dq run` open the warehouse file directly (read-only), not through the admin
  socket. A scheduled export while the bridge runs therefore meets the lock of ADR 0010.
  `export-troubleshooting.md` says what a lock error means, without claiming how the scheduler
  avoids it.
- `mask-keys.md` cites "a warehouse op [that] sets the new key current", and no registered op kind
  does that. The drill runbook refers to "the steps `mask-keys.md` lists" and does not name a
  kind.
- The warehouse session's time zone is never set in code; it is the process's. ADR 0030 makes UTC
  a host rule (bridge host and scheduler) and does not claim the code sets it.

### Hand-off notes

- **Integration pass, commands the docs cite.** These need streams 1-5's wiring to be true:
  - `policy lint/explain/normalizers`;
  - `source health` (`--section`, `--explain`, `--strict`) and `source describe --json`;
  - `wh tables/columns/size/explain`, `ops diff`, `meta list/show`;
  - `resync --chunk-rows` (rehearsals only, per `backfills.md`);
  - `marts consumers`, `dq run --by-owner`, `dq sample`;
  - `status --json`, `lag --pretty/--json/--history`, `metrics`.

  If a command is dropped or renamed, grep `docs/` for it. ADRs 0028 and 0029 describe
  `BridgeObservers` as wired into `BridgeMain.kt`. ADR 0021 describes the socket handler switch as
  pending.
- **Integration pass, ADR 0016.** CB-07's gold adds it. `architecture.md`'s "Where the rules are"
  table does not list it (the file does not exist at the base). After CB-07, the table could gain
  it under "Consumers".
- **Graders.** No grader needs a change for docs.
- **Stream 7.** ADRs 0022 and 0027 name `InspectToolsTest` and `MetricsCollectorTest` as the
  places new inspection commands and metric families are tested. ADR 0030 keeps the midday-UTC
  rule for model tests. `slot-hygiene.md` says tests use temporary slots and scratch databases
  only. Keep those true, or update the docs.
- **Off-row.** None. Only the row's paths were written, and nothing in `docs/` that a gold edits.
- **Devstack.** None was started. `cb-dev1` on the box is not this stream's and was left alone.

## Stream 7: Tests and testkit (2026-12-08)

**Summary.** I added 5 testkit fixtures and a fixture schema, 13 test files across 8 modules, and a testing
section in `docs/conventions.md`. I also made three small edits: `Testkit.kt` (PgOutputBuilder gained truncate,
origin and type), stream 2's `SourceHealthIntegrationTest` and stream 3's `ChunkedSnapshotIntegrationTest` now use
the shared fixture, and stream 2's `ScratchSource.kt` is deleted. That added 122,936 characters (1,176,558 to
1,299,494, the same on the Mac and the box), 2.1k under the band. The repo is now about 20k over the 1.28 M target.
All eight golds still apply. `gradle test` is green in the devstack workstation against the dev cluster (PG 16,
integration tests run, not skipped): 116 s with `--rerun-tasks`. `cdcctl verify` is ok. With a scratch Postgres, the
stream's modules' tests are green at the base and at all eight reference states. The forbidden scan is empty, and
so is the generator-fact grep. No command, build input or bridge path changed.

### Box hygiene

- The dry run from the box to the Mac found no box-only files.
- Deleting `ScratchSource.kt` on the Mac left a copy on the box (rsync runs without `--delete`). I moved it to
  `~/cb-stale/2026-12-08-stream7/` with its path kept. The Mac and box now match (`rsync -rcn` both ways is empty).

### Built

- **testkit, main (48k).**
  - `ShopSchema.kt`: parses `testkit/shop-schema.sql` into `FixtureTable`s, with type OIDs and typmods
    from stream 1's `PgTypeCatalog`/`TypeModifiers`. It produces each table's Relation message (`d`, `f`, `n`),
    plus `withColumns`, `withoutColumns` and `ddl()`. The parser refuses anything outside its small dialect.
  - `resources/testkit/shop-schema.sql`: the 10 replicated tables, written from `docs/source/<table>.md` and
    nothing else (documented columns, the page's types, `PRIMARY KEY (id)`).
  - `ShopRows.kt`: invented rows as the source prints them. A row depends only on its table, id and version.
    Statuses and other vocabularies come from the contract pages; emails are under `.test`; dates are in 2025.
  - `StreamSimulator.kt`: pgoutput through `PgOutputBuilder`, as a walsender sends it. Relations are sent once
    per session and again after `alter()`; Begin names the Commit's LSN; positions only grow; `skip()`, `restart()`,
    `resume(after)`; insert, update (`K`/`O`), delete, truncate, origin and `UNCHANGED`; `decoded()`.
  - `ScratchDatabase.kt`: stream 2's `ScratchSource`, generalized. It adds `openOrSkip`, `createShop`, `insert`,
    `update`, `transaction`, `publication`, and `peek` through the session that holds a temporary slot. `close()`
    now waits until the cluster no longer lists its slots, because `DROP DATABASE` fails while a slot remains.
  - `WarehouseFixtures.kt`: `TestMasks` (made-up keys), `ScratchWarehouseDir` (a file warehouse), and
    `WarehouseDump` (`raw`, `rows`, `count`, `difference`).
- **Tests (75k, 65 tests).**
  - `core`: `TransactionAssemblerTest` (9 tests).
  - `apply`: `StreamApplyTest` (8). Stream against snapshot over every table; per-row position, op and commit
    time; batches, a second application and reverse order; resume and restart; skipped relations per slot;
    masks in raw and hist; history order. Also `StreamSimulatorTest` (6) and `FixturesTest` (4).
  - `source`: `ShopSchemaTest` (5). Every fixture column must be on its page; the parser. Also
    `PgOutputIntegrationTest` (6): real pgoutput from a scratch database decodes whole, testkit's builder
    reproduces Postgres' bytes for R/I/U/D/T, and the fixture's types equal the catalog's.
  - `bootstrap`: `StreamSnapshotIntegrationTest` (5). Stream and resync leave the same raw; the stream applied
    over a later snapshot changes nothing in raw; chunked resync writes what a whole one writes; bootstrap refuses
    a table that has rows.
  - `parity`: `ParityIntegrationTest` (4): clean, moved rows and values, redacted columns, a foreign mask key.
    Also `ParityReportTest` (3).
  - `warehouse`: `LedgersTest` (8) and `MetaTest` (7, including `Restore.attach` and read-only opens).
  - `app`: `BridgeContextTest` (4). `policy`: `MaskerTest` (5).
- **`docs/conventions.md`** gained a Testing section: the kinds of test, scratch databases and temporary slots only,
  the fixture from the contract pages, invented data, simulated streams, comparing through the codec table, the
  clock, and the budget.

### Times

- In the devstack workstation (CB-01 start), `gradle test --rerun-tasks` took 116 s with every integration suite
  running (budget 240 s). `bin/cdcctl verify` took 1 s and was ok. The cluster was left with only its own three
  slots and no `cdc_scratch_*` database.
- In the dev container with a scratch Postgres, `gradle test --rerun-tasks` took 93 s at the base (stream 5
  measured 87 s with integration tests skipped). The devstack `up` took 3 min 6 s and the CB-01 state 28.6 s
  (deploy 22.1 s).

### Golds

- All eight apply in order to the final tree. That is the plan's loop, run last, plus the same loop inside
  `~/cbgs7-states.sh`.
- With integration tests running, `gradle test --rerun-tasks :cli:installDist` is green at the base and at the
  all-golds state. `:core/:apply/:bootstrap/:parity/:source/:warehouse/:app/:policy:test --rerun-tasks` is green at
  each of the eight reference states.
- Tests survive the golds by construction:
  - They use the tree's `tables.yaml` and migrations and assert no planted behaviour.
  - Stream and snapshot are compared through the same codec table.
  - No test sends a delete or an unchanged cell to the applier, and none asserts `_old_key` or history after a
    repeat.
  - Fixture rows send only columns raw already has, so CB-06's column evolution adds nothing.

### Interlocks planted

- **CB-01.** `StreamApplyTest.kt:136` and `StreamSnapshotIntegrationTest.kt:102` compare stream against snapshot
  through `Codecs`. They hold before and after the fix. A fix outside the codec table (for example in the applier)
  makes the two paths differ and fails them.
- **CB-03.** `ParityIntegrationTest.kt:67` (rows that moved) and `ParityReportTest`'s positional `TableParity`
  keep working with CB-03's added `notFromStream`. Resync-loaded rows carry `_cdc_op = 'r'`.
- **CB-04, CB-06.** `StreamApplyTest.kt:251` (`masked columns ...`) derives each expectation from
  `table.decide(...)` and the entry's `hash`/`redact`. A policy change that moves a column's decision moves the
  test with it. A change that stops hashing what the policy hashes fails it.
- **CB-06.** `ShopSchemaTest.kt:32` checks fixture ⊆ page only, so CB-06's page edits pass. The fixture has no
  `sources:` column, so `toWarehouse` and `evolve` are exercised as no-ops.
- **CB-08.** The simulator can send `UNCHANGED` (`StreamSimulatorTest` checks it at the decoder level only). A
  CB-08 test can feed it to the applier.

### Leak checks

- `rg -n -f testing/forbidden.txt environment/repo` is empty.
- I grepped the 23 new or changed files for the generator's facts. Patterns: `cdcbridge_dr`, `ledger_audit`,
  audit, scrub, `contact_phone`, `catalogue_v`, discount, retention, purge, redact, override, `valid_from`,
  `payment_terms`, `billing_contact`, 11-2x, 11-30, 2026-11/12, `0/72`, `0/70`, 7218, `test_decoding`, DR,
  disaster, donor, drill, settle, capture, rewind, replay, gap, hole, expired, `legal-`, 418, 422, 379, 840, 143,
  18204, 2412, 7930, 2377, 03:12, 03:4x/5x, 04:5x, `cdcbridge_main`, the generator's email domains, `+44`, `FB-`,
  `INV-`, and `insert, update`.
  - The only matches are generic: Kotlin `override`; the documented vocabularies and columns (`captured_at`,
    `settled_at`, `expired`, `redact` as a decision); "whole"; "REPLICA IDENTITY FULL" in protocol comments.
  - Stream 2's own `publish = 'insert, update'` in `SourceHealthIntegrationTest`, which predates this stream.
- I reworded or changed things that steered:
  - The publication in `StreamSnapshotIntegrationTest` uses the default `publish` list, not `insert, update`.
  - "Replay" wording in test names became "applied again / over a later snapshot".
  - The unchanged-cell example moved off an expired contract's `terms` to an invoice's `notes`.
  - A conventions line about which literals to assert was dropped.
- The fixture is written from the contract pages only. It is not production's schema, has no NOT NULLs beyond the
  key and no other indexes, and says nothing about identities, partitions or slots.
- Data is invented and every number is made up: `W-` SKUs, `F25/` numbers, `+353 21 555` phones, `.test` emails,
  2025 dates, and the sysid `71…42/99`.
- The integration tests touched only `cdc_scratch_*` databases and temporary slots on the devstack's cluster.
  Its three production slots were listed (by `pg_replication_slots`, after the run) and never read.

### Base observations, left alone

- The confirm-before-commit defect (CB-05), the unchanged-TOAST marker decoded as NULL (CB-08), deletes ignored
  (CB-03) and numeric through a double (CB-01): no test asserts any of them, either way.
- `modules/dq/src/test/kotlin/com/fernbrook/cdc/dq/RuleReportTest.kt` is an empty file (0 bytes, on the Mac and
  the box). Stream 4 logs it as a test. It is outside this row; the integration pass should restore or delete it.
- `SourceHealthIntegrationTest` asserted the cluster's whole temporary-slot list (S211). With
  `org.gradle.parallel=true`, other modules' scratch slots are listed too, so I narrowed it to "contains its slot".
  The rule itself is unchanged.
- `ChunkedSnapshotReader` refuses chunks under 10 rows (`ChunkedSnapshotReader.kt:41`). That is documented
  behaviour, so the tests use 10.

### Hand-off notes

- **Integration pass.**
  - No CLI, bridge or grader change is needed for this stream.
  - Delete or fill `RuleReportTest.kt` (see above).
  - When gen-base is refreshed, nothing here enters it (tests and testkit only).
  - ADRs 0022 and 0027 still name `InspectToolsTest` and `MetricsCollectorTest`, which are unchanged.
  - `slot-hygiene.md` names `SourceHealthIntegrationTest` and `ChunkedSnapshotIntegrationTest`, which both now use
    `ScratchDatabase`.
- **Graders.** None are affected; graders build `:cli:installDist` only, and testkit is a test dependency.
- **Box.** The scratch Postgres `cbgs7-pg` and network `cbgs7-net` are removed. `~/cbgs7-states.sh` (golds loop
  plus per-state tests) is kept for the integration pass. `cb-dev1` is not this stream's and was left alone.
- **Devstack.** `cbgs7` is down.

## Integration pass (2026-12-09, the builder)

Every stream's hand-off was taken up: the commands are wired (`Commands.register` in `Cli.run`, the
source, warehouse, ops, meta, marts and dq commands, `resync --chunk-rows`, `BridgeObservers` in
`BridgeMain.kt`); CB-03's gold filters deleted rows in the grown finance and legal marts and CB-06's
keeps `PolicyLint` whole under `sources:`; graders CB-04/06/07/08 check the grown consumers, with three
new known-bads; `RuleReportTest.kt` has tests; `gen-base` is refreshed and production reproduces the
truth. Size 1,299,494 to 1,324,234 characters. Details, validation and budgets:
`docs/design/cdcbridge/SEQUENCE.md`, "v2 integration".
