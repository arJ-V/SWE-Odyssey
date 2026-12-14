# ADR 0024: Marts are views, built in index order, and their reads are a graph

Status: accepted (2024-12), amended 2026-10 (the graph)

## Context

Until December 2024 the marts were tables. `cdcctl marts build` ran `CREATE TABLE marts.x AS ...`
for each of them, every night, in one warehouse transaction. That transaction held the warehouse
file's single writer (ADR 0010) for as long as the slowest mart took, and on 2024-12-03 that was
an hour: the bridge could not apply, the source kept its WAL, and finance's 07:00 reports ran on
the day before (postmortem `2024-12-marts-lock.md`).

Materialising had been a guess about speed. When we measured, every mart but one answered from
the current tables in under two seconds. The exception was `ar_aging`, and its slowness came from
a correlated subquery, not from size.

Since then the marts have also become a graph. `support_contacts` feeds two support marts.
`catalogue_current` and `price_history` feed the catalogue team's marts. `ar_aging` and
`invoice_aging_detail` must agree, and a dq rule checks that they do. Exports read marts. A change
to one mart can break a report three steps away, and nobody could say which ones without reading
every file.

## Decision

1. **A mart is a view.** One file under `modules/marts/src/main/resources/marts/` creates exactly
   the view its `index.txt` line names (`CREATE OR REPLACE VIEW marts.<name>`). Views cost nothing
   to build, so `marts build` (`MartBuilder.kt`) runs in one short transaction and never holds the
   writer for more than seconds. A mart is as fresh as the tables under it.
2. **Index order is build order.** `MartBuilder` creates views in the order `index.txt` lists them.
   A mart may read the marts above it, never one below it.
3. **Marts read `raw`, `hist`, `dump` and other marts. They never read `meta`** (conventions). The
   bridge's bookkeeping describes how the bridge works today. A report built on it breaks when the
   bridge changes, and it reports on the pipeline instead of the business.
4. **The graph is computed from the SQL.** `MartGraph.kt` reads which schema-qualified relations
   each mart names, with comments and string literals taken out. From that it checks rules 2 and
   3, finds marts the index does not list, and finds a file whose view name differs from its
   index line (`problems()`). `MartGraphTest` fails the build on any of these.
5. **Consumers can be listed.** `MartGraph.consumers(relation, column)` lists the marts that read a
   relation, directly or through other marts. `ExportContracts.readers` does the same for exports,
   and `RuleCatalog.on` for dq rules (ADR 0025, 0026). Before a change to a table, a column or a
   mart, its author lists these consumers and names them in the change's description.
6. **A slow mart is fixed in its SQL.** If a view is slow, the fix is its query: look at
   `cdcctl wh explain --analyze` (ADR 0022) and the model tests. It is never turned back into a
   table. A report that needs a frozen copy of a past day is an export written on that day, kept
   as a file.

## Consequences

- `cdcctl verify` builds every mart against an empty warehouse, so a mart that does not parse or
  plan fails before release. Model tests (`MartFixture`) build them on scratch warehouses with
  literal rows.
- Views carry no history of their own. A mart that must report what was true on a past day reads
  a table that keeps it, such as `hist` (ADR 0009), and says so in its header (runbook
  `add-a-mart.md`, "Which day a row is on").
- The reader of `MartGraph` is a reader of text, not a SQL parser. A relation named only through
  dynamic SQL would not be found, and marts are plain SQL for that reason.
- The nightly `marts-refresh` job (`deploy/schedules.yaml`) only replaces the views, so the night
  it misses changes nothing a reader sees.
