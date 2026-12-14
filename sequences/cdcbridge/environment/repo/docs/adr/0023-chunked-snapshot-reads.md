# ADR 0023: Chunked snapshot reads, off by default

Status: accepted (2026-09)

## Context

Bootstrap and resync read a table from one consistent snapshot of the source and stamp every row
with the snapshot's position, so stream changes after the snapshot always win (ADR 0002, rule 3;
runbook `bootstrap-a-table.md`). `SnapshotReader` does this with one statement per table:
`SELECT <every column>::text ... ORDER BY <key>`. On the tables we replicate today, that
statement takes seconds.

It will not stay that way. Tables grow, and a single statement over a large table sorts the
whole table before it returns its first row. While it sorts, nobody can tell a slow read from a
stuck one: the deploy log shows nothing for minutes.

What must not change is just as clear. A snapshot read is one snapshot: every row read as of the
same instant, all stamped with the same position. Reading in independent pieces, each in its own
transaction, would give rows from different instants under one stamp. The LSN guard would then
let an older value overwrite a newer one, which is the exact failure ADR 0002 exists to prevent.

## Decision

`ChunkedSnapshotReader.kt` (`modules/bootstrap`) reads a table in key ranges inside **one**
`REPEATABLE READ, READ ONLY` transaction:

1. The transaction's first statement takes the snapshot's position, exactly as `SnapshotReader`
   does.
2. Each chunk is `SELECT ... WHERE (k1, k2) > (last k1, last k2) ORDER BY k1, k2 LIMIT n` over
   the merge key (`KeyRange.kt`). Postgres compares row values column by column in the key's
   own order, so consecutive chunks neither overlap nor skip a row.
3. A key with a nullable column is refused (`KeyRange.of`), because a NULL in a row comparison
   is never greater than anything, and its row would never be read. Merge keys are primary keys
   or unique indexes over NOT NULL columns (ADR 0014), so this refusal only ever catches a mistake.
4. The last key of a chunk is passed back as text and cast to the key column's type as
   `format_type` prints it. Every value is read as `::text` and decoded through the codec table
   (ADR 0018), the same as the whole-table read.
5. Progress is reported after each chunk (`SnapshotProgress.kt`): rows so far, the planner's
   estimate when the table has been analysed, the rate and the time left. Lines are throttled so a
   deploy log stays readable.

The chunked reader hands on the same rows as `SnapshotReader` for the same table, filter and
snapshot: each row once, with the same values and the same position. Only their order differs.
`SnapshotReader`'s `ORDER BY` sorts the text forms of the key, while the chunked reader sorts the
typed key. The applier does not depend on the order. `ChunkedSnapshotIntegrationTest` compares the
two readers on a scratch database, over a composite key of several types, a filter, a partitioned
root, a chunk size that divides the table exactly, and a nullable key.

**It is off by default.** `Resync.table` uses it only when it is given a chunk size. Nothing in
bootstrap, the op kinds, deploy or the stream changes, and a release that does not ask for chunks
reads exactly as before.

## Consequences

- The snapshot is still one transaction. A chunked read of a large table holds back the source's
  vacuum horizon for as long as it runs, the same as the whole read does. Chunking makes the read
  observable and lets the source plan each chunk as an index range scan. It does not make the
  read shorter for the source. Large reads are scheduled with the storefront DBAs, like any long
  transaction (2024-09 postmortem, runbook `backfills.md`).
- The estimate in the progress line is the planner's, and the data team does not run `ANALYZE`
  on the shop's tables (ADR 0020). On a table that was never analysed, the line shows counts and
  rate without a percentage.
- A chunk size is a property of the read, not of the table. It is not stored in `tables.yaml`.
- If the stream ever needs a chunked *bootstrap*, it gets the same reader behind the same kind of
  flag, and a test that compares it with the whole read.
