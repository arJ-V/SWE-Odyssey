# Runbook: inspecting the warehouse

Most questions about the warehouse are asked again and again, and a read-only tool answers each
of them the same way every time (ADR 0022). This runbook says which tool answers which question,
and the rules for asking anything the tools do not answer.

## Which tool

| Question | Tool |
|---|---|
| Which tables are there, roughly how big, and are they catalogued? | `cdcctl wh tables [--schema S] [--like P] [--exact] [--undocumented]` |
| What are this table's columns, and what does the policy and the catalog say about each? | `cdcctl wh columns raw.<table>` |
| Where does the file's space go? | `cdcctl wh size [--top N]` |
| Why is this query or mart slow? | `cdcctl wh explain "SELECT ..."`; `--analyze` runs it (reads only) |
| What did the bridge record about positions, batches, ledgers or keys? | `cdcctl meta list`, `cdcctl meta show TABLE` |
| Which ledger steps are applied, pending or refused, and what number is next? | `cdcctl ops diff` (`--all` for every step) |
| What did one row look like over time? | `cdcctl wh history <table> <key>` |
| Who reads this table or column? | `cdcctl marts consumers RELATION [--column C]` |
| Anything else | `cdcctl wh query "SELECT ..."` |

Every tool works with the bridge running (through its admin socket) or stopped (the file opened
read-only). The last line of the output says which.

## Rules

- **Read-only, always.** None of these tools writes, and nothing on this page needs a read-write
  open of the warehouse. If a question seems to need one, it is not an inspection question: it is
  a change, and changes are ops steps (ADR 0008).
- **Never open the file read-write by hand.** A `duckdb .cdc/warehouse.duckdb` without `-readonly`
  takes the writer's lock (ADR 0010). With the bridge stopped, an accidental statement in that
  session changes the warehouse outside every ledger.
- **Estimates first.** `wh tables` gives estimated counts unless `--exact` is given. An exact
  count of `hist` scans the whole table, which is worth doing once, on purpose.
- **Bound your own queries.** `wh query` has a deadline through the socket (ADR 0021). Without the
  bridge it runs until done. Put a `LIMIT` on exploratory queries, and `wh explain` anything that
  reads `hist` without a key condition before running it.
- **Page `meta`, do not dump it.** `meta show` pages in key order with `--after` (keyset paging),
  so a page is stable while the bridge appends. `--where column=value` filters by a column's text.
  Positions print as `X/Y`, and `--raw` shows the stored number (ADR 0019).
- **Marts never read `meta`; people may.** `meta` is the bridge's bookkeeping. It is the right
  place to answer a question about the bridge, and the wrong place to build a report on (ADR
  0024).
- **Bookkeeping columns are not drift.** `wh columns` lines `raw` up against `hist`. Columns whose
  names start with `_` are each schema's own bookkeeping (ADR 0002, 0009) and are not reported
  as differences.
- **Size is not usage.** `wh size` reports blocks. DuckDB never shrinks the file, so free blocks
  after a large resync are space a later checkpoint reuses, not a leak. A table's blocks are an
  upper bound, because blocks are shared between columns.
- **Plans before tuning.** A slow mart is fixed in its SQL (ADR 0024). Start from `wh explain
  --analyze` on the mart's own query, find the operator that dominates, and test the rewrite with
  the mart's model tests before release.

## Questions the tools deliberately do not answer

The tools describe structure, not values: no histograms, no null counts per column, no minimum or
maximum per segment (ADR 0022). When you need a value question answered, write the query, read
its result, and be ready to explain it. Before it goes into a ticket or a channel, ask whether the
result includes personal data. Hashed columns are hashes, but a hash that joins to a known person
identifies them as well as the value would. Share counts, not rows.
