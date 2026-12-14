# ADR 0013: Operator imports: ERP customers and price lists

Status: accepted, July 2026

## Context

Two files arrive from outside every week or so. Finance's ERP exports the customer accounts (the name a
customer trades under, its registered company, contact, depot, credit limit and whether it is "on stop"),
and the buying team sends a price file when prices change. Both used to be typed into the console by hand.
The bundle has no CSV gem, and the files come from spreadsheets: quoted fields, commas in names, a byte
order mark now and then.

## Decision

- **A small CSV reader of our own.** `Imports::CsvFile` (`app/services/imports/csv_file.rb`) reads and
  writes RFC 4180 with a header row, strips a byte order mark, and reports a bad row by line number. Every
  import and every CSV report uses it.
- **ERP customers** (`app/services/imports/erp_customers.rb`, `bin/rails imports:customers[path]`). New
  accounts are created; existing ones take the ERP's values for the fields the ERP owns. Each customer is
  saved through the model, so its changes are validated and in the audit trail with the file as the actor
  (`import:<file name>`). An account on stop is put on hold with reason `erp` (`Credit::Holds`, ADR 0008); an
  account taken off stop has that hold lifted, and holds credit control placed for other reasons are left
  alone. `DRY_RUN=1` reports what would change and saves nothing. The other way, `imports:erp_holds` writes
  the on-stop file for the ERP (`app/services/imports/erp_holds_export.rb`).
- **Price lists are drafts until their day** (shift 0031-price-lists, `app/models/price_list.rb`). A price
  file is imported as a draft list (`app/services/imports/price_list.rb`, prices in pounds and pence as the
  buying team writes them); a change of more than a set share either way is listed as a warning for the
  buying team to confirm. The list is applied on its effective date by `imports:apply_price_lists` (05:00
  daily; `app/services/imports/price_list_apply.rb`), which updates and adds products in bulk and writes their
  audit events with the run's actor, since bulk writes skip model callbacks (ADR 0005). Draft orders are then
  repriced (`crateline:reprice`).
- **Idempotent by file.** A file is imported once: the ERP import compares values and saves only changes; a
  price file already imported for the month gets a suffixed reference (`PL-2026-10-B`) rather than a second
  copy of the same list.

## Consequences

- An import is an ordinary, audited change: support can answer "who changed this account" from the trail.
- Price changes are visible in advance (`imports:price_list_report`), and a mistake in a file is caught as a
  draft rather than on customers' invoices (postmortem 2026-07-price-list-in-pence).
- The ERP stays the owner of the fields it sends. A change made in the console to one of those fields is
  overwritten by the next import; the console's customer form says which fields those are.
