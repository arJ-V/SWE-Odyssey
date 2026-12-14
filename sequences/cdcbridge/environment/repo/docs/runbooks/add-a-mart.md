# Runbook: adding or changing a mart

Marts are views in schema `marts`, one SQL file each under `modules/marts/src/main/resources/marts/`,
built in the order of `index.txt` by `cdcctl deploy --component marts` (or `cdcctl marts build`).

1. Write the view; read `raw` for current state and `hist` for transitions (ADR 0009).
2. Add it to `index.txt` after the marts it reads, and to `docs/warehouse/catalog.yaml`.
3. `cdcctl verify` builds every mart against an empty warehouse.
4. Exports on top of marts are `modules/exports/src/main/resources/exports/<name>.yaml`.

## Rules for a mart

- **One view, one file, one index line.** The file creates exactly the view its index line names
  (`CREATE OR REPLACE VIEW marts.<name>`). A mart may read the marts listed above it, never one
  below it: `MartBuilder` creates views in index order. `MartGraphTest` (`gradle :marts:test`)
  fails on a mart that reads one built after it, one the index does not list, or `meta`.
- **Read `raw` for state, `hist` for transitions, other marts for shared meaning.** When two
  reports must agree (the backlog and the contact report, the aging detail and `ar_aging`), the
  later one reads the earlier one, or both follow the same written rule and a dq rule checks they
  agree (`ar_aging_matches_detail`). Never copy another mart's logic into a new one.
- **Never `meta`.** The bridge's bookkeeping is for `cdcctl status` and `cdcctl lag`; a mart that
  reads it couples a report to how the bridge works today.
- **An as-of day comes from the data, not the clock.** A report that ages things (receivables,
  backlog, renewals) takes its day from the newest row it reads, so a rebuilt or restored
  warehouse reports what it reported. Say in the header which day it is and why.
- **Exact amounts.** Sums of DECIMAL columns stay DECIMAL. DuckDB divides DECIMALs in floating
  point: round a share and cast it back to the column's scale before summing it (see
  `vat_return`). Rates and percentages may be floating; amounts may not.
- **Masked columns stay masked.** A mart may group, join and count by a keyed hash (ADR 0005: the
  same value hashes the same everywhere), and must never try to recover what it masks. A new
  mart that reads a hash is a consumer of the masking: list it in the change's description.
- **Write the header.** The comment at the top of the file is the mart's documentation: who reads
  it, what one row is, every rule a reader could get wrong (what is excluded, which day a row is
  booked on, what a NULL means). The catalog entry repeats the columns in a line each.
- **Catalog it with its columns.** A new mart goes into `docs/warehouse/catalog.yaml` at the end of
  `tables:`, with its owner, a one-line description naming its file, and one line per column. The
  gate checks only that the entry exists (G5); the columns are for the readers.

## Changing what a mart reads

A change to a table, a column, a masking or a policy decision is not done until every consumer
still gives the same answer for the same rows. Consumers are marts, exports and dq rules, and a
mart can be a consumer through another mart (`channel_mix` reads `support_contacts`, which reads
`raw.support_tickets`).

- Find them by relation and column. `MartGraph.consumers(relation, column)` lists the marts that
  read a relation and name the column, then every mart built on those;
  `ExportContracts.readers(relation, column)` lists the exports, directly or through a mart;
  `RuleCatalog.on(relation)` lists the dq rules by their `table:`. A plain `rg -n '<table>'
  modules/*/src/main/resources` finds the same files and nothing else.
- Check each one against its model test. Model tests state a mart's answer for a handful of rows;
  they must still pass. Changing an expected value in a model test is changing the report: the
  reading team signs it off (2025-05 postmortem).
- A consumer read through another mart (channel_mix through support_contacts) is checked through
  that mart, never by hand-feeding its input: its tests feed `raw` and run the whole chain.

## Model tests

A mart gets a model test in `modules/marts/src/test/kotlin`: a scratch warehouse
(`ScratchWarehouse`, the baseline and this tree's migrations) with every mart built, rows put
into `raw`, `hist` or `dump`, and the mart's rows compared with the expected ones (`MartFixture`).

- Feed a mart through its real inputs. Stub an input mart (`MartFixture.stub`) only when the
  test is about the mart on top and the input has tests of its own (`category_mix` on
  `catalogue_current`).
- Name the columns you check: a mart may gain columns without breaking its tests.
- Times at midday UTC, so the session's time zone never moves a row to another day; amounts as
  strings, so nothing passes through a double on the way in. Numbers are compared without
  trailing zeros.
- One test per rule a reader relies on (what is excluded, how a repeat is counted, which day a
  row is booked on), named for the rule.

## Exports

- An export reads marts, or (for the oldest four) raw tables; never `meta`.
- New exports declare `columns:`, the header the receiving system imports, in order.
  `ExportContractsTest` runs each declared export's query with no rows and fails when the header
  differs. The first four predate `columns:`; `ExportFilesTest` pins their headers instead.
- `:date` is the business date the export is for. Say in the definition's comment which rows a
  date selects, and what a run for an earlier date gives (a mart with an as-of day ages from the
  data, not from `:date`).
- `owner:` is one of the catalog's teams; the owner answers for the receiving system.

## Data-quality rules

- A rule's `sql` returns the violating rows, keyed so a reader can look one up. Name the rule for
  what must hold, not for what goes wrong.
- `owner:` is the team that answers for a failure, `table:` the relation it checks (`hist` for a
  rule over every history table). The `dq run` report groups by owner.
- `severity: warn` is for a rule whose violations are business cases another team reviews (an
  over-refund goes to finance's review queue), not faults in the data path; everything else is
  `error`.
- Add the rule to `dq/index.txt` above the last three lines (rules are independent; order does not
  matter, and the file's end is where releases append).
- `DqRulesTest` runs every rule on an empty warehouse and on a consistent ledger, and breaks each
  owned rule once: give a new rule its line in `breaks`.

## Which day a row is on

Most questions about a report are about its day. The marts book rows as follows; a new mart says
the same in its header, and an export on it says which rows a business date selects.

| Mart | One row is | Its day is | As of |
|---|---|---|---|
| `revenue_by_month`, `vat_return` | a month or quarter and currency | the invoice's issue time | all invoices |
| `invoice_status_daily` | a day and status | the invoice's issue time | all invoices |
| `ar_aging`, `invoice_aging_detail` | a bucket, or an open invoice | due date against the as-of day | the last day an invoice was issued |
| `daily_captures` | a day | the capture time of a capture change in `hist` | changes received |
| `cash_flow_daily` | a day and currency | settlement time (in), refund creation (out) | current state |
| `payment_methods`, `refund_rates` | a month | settlement time; refund creation | current state |
| `payment_failures` | an authorization day and method | authorization time | current state |
| `customer_lifetime` | a customer and currency | first and last issue times | all invoices |
| `ticket_backlog` | channel, priority and age | the day opened, against the as-of day | the last day a ticket was opened |
| `first_response`, `support_contacts` | a ticket | the time opened | current state, plus `hist` for the first move |
| `channel_mix` | a month and channel | the day opened | all tickets |
| `contract_register`, `contract_renewals` | a contract | end date against the as-of day | the last day a contract changed |
| `contract_events_daily` | a day | the event's own time | all events |
| `catalogue_current`, `category_mix` | a product and region (and account) | the catalogue's business day | the catalogue |
| `price_history`, `price_changes` | a day's price, or a change | the business day | every day kept |
| `table_freshness` | a raw table | the newest bridge write | now |
| `apply_throughput` | a day and table | the bridge's write time | changes received |

"Current state" marts move when the shop changes a row (a refund that fails after it was created
leaves its day's money out); "changes received" marts move only when the bridge receives a
change, and a resync's snapshot reads never count. When two marts disagree, check this table
before the data: they usually book on different days.
