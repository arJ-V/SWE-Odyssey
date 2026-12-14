# Architecture

```
 shop (Postgres 16)                         cdcbridge (JVM)                         warehouse (DuckDB)
 app.* tables --- publication cdc_main ---> slot cdcbridge_main ---> decode ---> raw.<table>   current state
                                            (pgoutput, proto 1)     policy       hist.<table>_changes
                                                                    apply        meta.*        bookkeeping
                                            confirm <--- commit ----+            marts.*       views
```

## Modules

| Module | What |
|---|---|
| `core` | pgoutput decoder (protocol 1, length-checked), messages, relation cache, transaction assembly, codecs (text to typed values), `Lsn` |
| `policy` | `tables.yaml` (ADR 0004), masking (ADR 0005), schema map (source types to DuckDB types), untyped YAML |
| `source` | connections, the replication stream, slot peek, inspection (slots, publications, describe), the DBA interface client, the source ops ledger |
| `warehouse` | the DuckDB file (ADR 0010), migrations and ops ledgers (ADR 0008), `meta`, attach and restore, the admin socket |
| `apply` | the applier and history writer (ADR 0002, 0009), the confirmer (ADR 0003), fault points (ADR 0015), the stream loop |
| `bootstrap` | snapshot reads, bootstrap and resync, their op kinds |
| `parity` | `verify-parity` |
| `dump` | the nightly catalogue dump (ADR 0012) |
| `marts`, `exports`, `dq` | consumers: views, CSV exports, data-quality rules (SQL and YAML under `src/main/resources`) |
| `observe` | `cdcctl status`, `lag`, `metrics` and the bridge's metrics endpoint |
| `app` | the bridge process and the shared context |
| `cli` | `cdcctl` |
| `testkit` | scratch warehouses, a pgoutput message builder |

## Data flow

The bridge reads whole transactions, groups them into batches, and applies each batch in one
warehouse transaction: merges into `raw`, appends to `hist`, and records `meta.applied_batches`
and `meta.checkpoints`. Then it confirms the batch's position to the source (ADR 0003).

Columns are decided by `tables.yaml`; values are decoded from pgoutput's text format by the codec
table, so the same row read by a snapshot (bootstrap, resync) or from the stream gives the same
warehouse value.

## Deploying

`cdcctl deploy --all` is how every change reaches production (runbook `release.md`). The working
tree's warehouse is `.cdc/warehouse.duckdb` (git-ignored); when it is missing, deploy attaches a
copy of production's (`/srv/cdc-production/warehouse.duckdb`, read-only) and brings it to the tree.

## Before the bridge

The warehouse predates the bridge: it was created in 2024-03, when the bridge replaced hourly
extracts, and some of what it holds did not come from the shop's stream. Rows the bridge wrote
carry the position of the change that wrote them (ADR 0002).

## Identities

The bridge and cdcctl connect as `cdc_builder` (LOGIN, REPLICATION, CREATEDB; read-only on `app`;
the DBA interface; owner of `cdc_state`). In rehearsal clones, `shop_sandbox` writes as the
storefront would.

## Decoding, in more detail

The decoder (`PgOutputDecoder.kt`) reads pgoutput protocol 1 and checks every message's length
against the protocol's field table (`MessageLayout.kt`). A message that is longer or shorter than
its fields stops the stream with the message's position. It is never skipped. Relations are cached
from Relation messages (`RelationCache.kt`), and transactions are assembled whole, from Begin to
Commit, before anything is applied (`TransactionAssembler.kt`).

Values arrive as text. The codec table (`Codecs.kt`) turns each column's text into the value the
warehouse stores, and it is the only code that does (ADR 0018). Around it, `modules/core` has
what is needed to *describe* values without storing them: the built-in type catalogue
(`PgTypeCatalog.kt`), typmods (`TypeModifiers.kt`), arrays, ranges, intervals, money and network
types, and the registry of the shop's enums and domains (`TypeRegistry.kt`). Every one of them
passes its scalar parts back to the codec table. `MessageTrace.kt` prints a message stream one line
per message for diagnosis. Positions are `Lsn` values, with arithmetic and formatting in
`LsnMath.kt` (ADR 0019).

## Reading the source

`modules/source` holds every connection to the shop: the replication stream
(`ReplicationStream.kt`), snapshot reads for bootstrap and resync, the DBA interface client
(`CdcAdmin.kt`), the source ops ledger (`SourceOps.kt`), and the inspection commands. The
inspection commands are `source slots`, `publications`, `describe` and `peek` from the start, and
since 2026-09 `source health` and `describe --json`.

`source health` reads the replication settings, every slot, the publication against `tables.yaml`,
the replica identities of the tables the policy names, and activity that holds decoding back, in
one read-only snapshot of the catalogs (ADR 0020). Each finding has a stable code (`S1xx` to
`S5xx`, `HealthRules.kt`). The command touches no slot and reads no rows of `app`.

## Inspecting the warehouse

While the bridge runs it owns the warehouse file and answers reads on `.cdc/admin.sock` (ADR 0010).
The socket speaks two protocol versions (ADR 0021). Version 1 is one line of SQL and tab-separated
text. Version 2 adds deadlines, row caps and unambiguous escaping, and runs each read on a
duplicate connection that sees committed batches only. The bridge's socket still runs the version 1
handler (the switch is ADR 0021's open decision); a version 2 request is answered there in version 1
form, which the client reads, and the deadline is the client's. The read-only tools (`wh tables`, `wh
columns`, `wh size`, `wh explain`, `ops diff`, `meta`) all read through one `WarehouseReader`:
the socket when the bridge answers there, the file opened read-only when it does not (ADR 0022).

```
 cdcctl wh tables ...  ─┐
 cdcctl meta show ...   ├─ WarehouseReader ─┬─ bridge running:  admin socket (v1 handler; v2 once ADR 0021 switches it)
 cdcctl lag --history  ─┘                   └─ bridge stopped:  .cdc/warehouse.duckdb, read-only
```

## Snapshot reads

Bootstrap and resync read a table from one consistent snapshot and stamp every row with the
snapshot's position (ADR 0002). `SnapshotReader` reads with one statement. `ChunkedSnapshotReader`
reads the same rows in key ranges within the same single snapshot, with a progress line, and is
used only when a resync is given a chunk size (ADR 0023). Both decode through the codec table,
hand their rows to the applier, and are recorded in history as `r` (ADR 0009).

## Consumers

The marts, exports and data-quality rules are SQL and YAML under each module's
`src/main/resources`, built and checked by `cdcctl verify` against an empty warehouse:

| | Where | Built | Checked by |
|---|---|---|---|
| marts | `modules/marts/.../marts/*.sql`, `index.txt` | views, in index order (ADR 0024) | `MartGraphTest`, model tests, `MartCatalogTest` |
| exports | `modules/exports/.../exports/*.yaml`, `index.txt` | CSV per business date (ADR 0025) | `ExportContractsTest`, `ExportFilesTest` |
| dq rules | `modules/dq/.../dq/*.yaml`, `index.txt` | queries returning violating rows (ADR 0026) | `DqRulesTest` |

Together they form a graph. Marts read `raw`, `hist` and the marts above them, exports read
marts, and rules read either. `MartGraph`, `ExportContracts.readers` and `RuleCatalog.on` answer
"who reads this relation or column?" from the files themselves, so a change can name its
consumers and their owners before it merges.

## Watching the bridge

| Question | Answered by | From |
|---|---|---|
| Where is the bridge, now? | `cdcctl status` (`--json` for scripts) | `meta.checkpoints`, the bridge's slot, drift from `Status.drift()` |
| How far behind is each slot? | `cdcctl lag` (`--pretty`, `--json`) | `pg_replication_slots` |
| What did the bridge apply, and when? | `cdcctl lag --history` (`--by day/hour`, `--batches`) | `meta.applied_batches`, rows as stored |
| The same, over time | the metrics endpoint, `cdcctl metrics` (ADR 0027, 0028) | durable state only |
| How did the bridge stop? | `.cdc/last-stop`, the bridge log's last line (ADR 0029) | `meta.checkpoints` after the last batch |
| Is the source healthy for replication? | `cdcctl source health` (ADR 0020) | the source's catalogs |

None of these writes the warehouse or the source. The bridge runs its observers (the endpoint and
the stop report) beside the stream (`BridgeObservers.kt`). They read through their own admin
handler and never through the applier's connection.

## A working tree's state

Everything a working tree's bridge and cdcctl keep is under `.cdc/`, which is git-ignored:

| Path | What | Written by |
|---|---|---|
| `.cdc/warehouse.duckdb` (and `.wal`) | the tree's warehouse; production's, on the bridge host | deploy, the bridge, ops (ADR 0010) |
| `.cdc/bridge.pid` | the running bridge's process id | `cdcctl run` |
| `.cdc/admin.sock` | the bridge's read socket (ADR 0021) | the bridge |
| `.cdc/bridge.log` | the bridge's log, appended | the bridge |
| `.cdc/metrics.addr` | the address of the metrics endpoint (ADR 0028) | the bridge, removed on a clean stop |
| `.cdc/last-stop` | the stop report (ADR 0029) | the bridge, as it exits |
| `.cdc/exports/<name>/<date>.csv` | exports written in this tree | `cdcctl export` |
| `.cdc/rehearse/<name>/` | a rehearsal's warehouse copy (ADR 0011) | `cdcctl rehearse new` |
| `.cdc/build.stamp` | when `bin/cdcctl` last built the CLI (conventions) | `bin/cdcctl` |

Deleting `.cdc/` loses the tree's warehouse and nothing else. `cdcctl deploy --all` attaches a
fresh copy of production's warehouse when the tree has none (see "Deploying" above).

## Where the rules are

The ADRs are numbered in the order they were written. By topic:

| Topic | ADRs |
|---|---|
| What reaches the warehouse | 0001 catalog, 0004 table policy, 0005 masking, 0017 policy lint |
| How it is written | 0002 apply contract, 0006 unchanged values, 0009 history, 0018 codec table, 0019 positions, 0023 snapshot reads |
| Not losing anything | 0003 confirm after commit, 0010 one writer, 0015 fault points |
| Changing things | 0007 source ops, 0008 ledgers, 0011 rehearsals, 0013 build inputs, 0014 replica identity |
| Reading and watching | 0020 the source, 0021 the admin socket, 0022 inspection, 0027 and 0028 metrics, 0029 the stop report |
| Consumers | 0012 the nightly dump, 0024 marts, 0025 exports, 0026 dq rules, 0030 clocks and days |

The runbooks (`docs/runbooks/`) say how to act under these rules, and the postmortems
(`docs/postmortems/`) say why several of them exist.
