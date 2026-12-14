# Conventions

- **Building.** `bin/cdcctl` rebuilds `:cli:installDist` when any file under `modules/`, `gradle/`
  or the root build scripts is newer than its last build, then runs the CLI. The Gradle daemon
  keeps later builds quick. Tests: `gradle :<module>:test`; everything: `gradle test`.
- **Offline.** Gradle runs offline from the image's cache; adding a dependency is a reviewed
  change of the build inputs (ADR 0013), not part of a feature.
- **Numbers and positions.** LSNs print as `X/Y`; the warehouse stores them as BIGINT.
- **Time.** Business timestamps are the shop's (`updated_at`, `captured_at`, ...); `_cdc_commit_ts`
  is the source's commit time; `_cdc_synced_at` is the bridge's clock. `-Dcdc.now` / `CDC_NOW` pin
  the bridge's clock in tests.
- **Ledgers.** Pick the next number after the highest applied (`cdcctl ops list`); never edit an
  applied step.
- **SQL.** Marts read `raw` and `hist`, never `meta`. Every new table, column and mart goes into
  `docs/warehouse/catalog.yaml`.
- **Commands writing the warehouse** refuse while the bridge runs (`cdcctl stop` first).
- **Tests** use `testkit`: `ScratchWarehouse.create()` (baseline plus this tree's migrations) and
  `PgOutputBuilder`.

## Testing

Rules for tests in every module. testkit holds the fixtures; it has no tests of its own (its build
has no test engine), so each fixture is tested where it is first used (`StreamSimulatorTest`,
`FixturesTest`, `ShopSchemaTest`).

- **Three kinds of test.** Unit tests need nothing. Warehouse tests use `ScratchWarehouse.create()`
  (in memory) or `ScratchWarehouseDir.create()` (a file, for read-only opens and restores); both
  start from `baseline.sql` and this tree's migrations, so a test sees the schema deploy would
  build. Integration tests need the dev cluster and run on a `ScratchDatabase`; they skip themselves
  (`ScratchDatabase.openOrSkip()`) where PGHOST is unset or the role cannot create databases, so
  `gradle test` passes on a laptop and in the image's warm build. Their names end in
  `IntegrationTest`.
- **Scratch databases only.** An integration test creates `cdc_scratch_<hex>`, works in it and drops
  it WITH FORCE in `close()`. It never reads or writes another database of the cluster, and never
  asserts what the cluster holds beyond its own database: other modules' integration tests run at
  the same time (`org.gradle.parallel`), with scratch databases and slots of their own.
- **Temporary slots only** (runbook `slot-hygiene.md`). `ScratchDatabase.temporarySlot()` holds the
  slot's session until `close()`, which waits until the cluster no longer lists the slot; `peek()`
  reads changes through that session without moving the slot. No test creates a permanent slot,
  consumes a slot, or opens a replication stream on a slot it did not create.
- **The shop's shape comes from the contract pages.** `testkit/shop-schema.sql` is the replicated
  tables as `docs/source/<table>.md` describes them, and `ShopSchemaTest` fails on a column its page
  does not list. A test that needs another shape (an identity other than the key, a partitioned
  table, a table without a key) creates that table itself, as `SourceHealthIntegrationTest` and
  `ChunkedSnapshotIntegrationTest` do; it does not add it to the fixture.
- **Invented data.** Rows come from `ShopRows` (or are written in the test): generic names, `.test`
  addresses, 2025 dates at whole minutes, no time zone turning a value into another day. No test
  copies a value from any environment's database or warehouse, and none asserts what an
  environment holds. Mask keys come from `TestMasks`; they are not any environment's keys.
- **Streams are simulated as a source sends them.** `StreamSimulator` writes pgoutput through
  `PgOutputBuilder`: Relation messages once per session and after a shape change, Begin naming the
  Commit's position, positions that only grow. `PgOutputIntegrationTest` checks that the builder
  writes the bytes Postgres writes for the same content; keep it passing when either changes. Feed
  the applier the simulator's `decoded()` transactions rather than hand-made `SourceChange`s, so a
  test goes through the decoder and the assembler as the bridge does.
- **Compare through the codec table, not around it.** To check what `raw` holds after a stream,
  compare it with the same rows read as a snapshot (`StreamApplyTest`,
  `StreamSnapshotIntegrationTest`): both paths decode through `Codecs`, so the comparison tests the
  applier and not a decoder; the codec tests in `core` pin the decoders' values.
  `WarehouseDump` prints both sides as text and `difference()` says which rows differ.
- **Tests state the house's rules, not one environment's history.** A test asserts what an ADR, a
  runbook or a contract page says the bridge does. A test that pins a behaviour nobody wrote down
  needs a line saying why, or a decision record.
- **The clock.** A test that compares `_cdc_synced_at` or ledger times pins the bridge's clock with
  `-Dcdc.now` (`System.setProperty("cdc.now", ...)`) and clears it afterwards. Commit times come
  from the stream (`StreamSimulator`'s clock), never from the wall.
- **Times and budgets.** `gradle test` stays under four minutes in the workstation. A model test
  builds a few rows, not a production's worth; DuckDB runs about a thousand single-row statements a
  second, so a test that needs volume goes through the bulk path (op SNAPSHOT). Compare large row
  collections with plain `==` (kotest's set matchers are quadratic on maps).
