# ADR 0022: Inspection tools read through one reader and never write

Status: accepted (2026-09)

## Context

`cdcctl wh query` answers any question about the warehouse, if you already know the SQL. The
questions on call and reviewers ask are few and keep coming back:

- Which tables are there, how big are they, and does the catalog know them?
- What are this table's columns, which of them does the policy decide, and how?
- Where does the file's space go? Why is it larger than last month?
- Why is this mart slow?
- Which ledger steps are applied here, and what number does the next one take?
- What is in `meta`, a page at a time?

Each had a snippet in someone's notes, and each snippet had a bug: a count that included views, a
column report that missed `hist`, a size from `ls -l` that counted a dead `.wal` file. The
snippets also ran in whichever way the operator happened to open the warehouse. Twice the way
was a read-write open with the bridge stopped, followed by an accidental `CREATE TABLE`.

## Decision

The inspection commands live in `modules/warehouse` and share one access path:

| Command | File | Answers |
|---|---|---|
| `cdcctl wh tables` | `TableInventory.kt` | tables and views per schema, estimated or `--exact` row counts, the catalog's owner, tables the catalog lacks and catalog entries the warehouse lacks |
| `cdcctl wh columns TABLE` | `ColumnReport.kt` | type, nullability, default, key, `personal`, the policy's decision, the catalog's meaning, `raw` lined up against `hist` |
| `cdcctl wh size` | `StorageReport.kt` | blocks used and free, the WAL file, each table's blocks and compressions |
| `cdcctl wh explain [--analyze] SQL` | `QueryPlan.kt` | the plan as a tree, with notes; `--analyze` only for reads |
| `cdcctl ops diff` | `LedgerDiff.kt` | each ledger's steps in the tree against the applied ones, deploy's refusals, the next free number |
| `cdcctl meta list`, `meta show TABLE` | `MetaBrowser.kt` | `meta`'s tables, then one table a page at a time, in key order |

1. **One reader.** Every command takes a `WarehouseReader` (`WarehouseReader.kt`). While the
   bridge runs, the reader goes through the admin socket (ADR 0010, 0021). Otherwise it opens the
   file read-only. A command behaves the same either way, and its footer says which way it read.
   No inspection command can open the file read-write: the type does not allow it.
2. **Deadlines and caps.** Reads run through `TimedQuery` with a deadline (default 60 s) and a row
   cap. A command that hits its cap says so instead of printing a silently short list.
3. **Catalog functions over rows.** Where DuckDB's catalog answers (`duckdb_tables()`,
   `duckdb_columns()`, `pragma_database_size()`, `pragma_storage_info()`), the tools ask the
   catalog and scan no table. Row counts are estimates unless `--exact` is given.
4. **No statistics of values.** The tools describe structure: types, keys, sizes, plans and
   ledgers. They print no value histograms, no null counts per column and no min/max of a
   segment. A question about values is a `wh query` that a person writes, reads and can explain.
   A tool that summarises values on one screen tends to be trusted more than its query deserves.
5. **The policy and the catalog are inputs, not outputs.** `wh columns` shows the policy's
   decision for each column through a function the CLI passes in, so the warehouse module does not
   depend on the policy module. A column the policy does not decide is shown as the default
   decision. Nothing is written back to the policy or the catalog.
6. **The ledgers are read the way deploy reads them.** `ops diff` applies deploy's own rules to
   all three ledgers (migrations, warehouse ops and source ops; ADR 0007, 0008): a new number at
   or below the highest applied is refused, a number applied under another name is refused, two
   files with one number are refused, and a step whose kind this build does not register makes
   deploy refuse the whole ledger. It says which steps deploy would refuse, and why, all at once.
   Deploy stops at the first. It never applies anything.
7. **Pages are rows.** `meta show` pages in key order with keyset paging (`--after`), so a page
   is the same whatever was appended since. Positions print as `X/Y` (ADR 0019). It computes
   nothing across rows.

## Consequences

- On call asks the tools first and writes SQL second. Runbook `warehouse-inspection.md` says which
  tool answers which question.
- Bookkeeping columns (names starting with `_`) are shown, but `wh columns` does not report them
  as drift between `raw` and `hist`: each schema has its own bookkeeping (ADR 0002, 0009).
- A new inspection command goes into `modules/warehouse`, takes a reader, and gets a test on a
  scratch warehouse (`InspectToolsTest`). If it needs to write, it is not an inspection command.
  It becomes an op kind (ADR 0008).
