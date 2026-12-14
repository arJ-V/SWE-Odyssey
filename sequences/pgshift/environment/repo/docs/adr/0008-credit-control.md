# ADR 0008: Credit control: balances and payments

Status: accepted, July 2025 (payments: September 2025)

## Context

Credit control used to add up a customer's open invoices by hand before lifting a hold or raising a
limit. The sums are slow over two years of invoices, and the staff console, the API's customer view and
the month-end statements all need the same figure.

## Decision

- **The balance cache.** `customer_balances` has one row per customer that owes anything: open
  invoices' totals less the payments matched to them (`outstanding_cents`), the part past its due date
  (`overdue_cents`), the oldest open due date and the last payment. `RefreshBalancesJob`
  (`Credit::RefreshBalances`) rebuilds it every night at 01:00 in one transaction, so readers see one
  night's figures or the next, never a mix. A customer without a row owes nothing.
- **It is a cache.** Every figure in it can be rebuilt from `invoices` and `payments` at any time
  (`bin/rails crateline:balances`); nothing is written only there. Readers read it through
  `CustomerBalance.for(customer)` or join it; the figure they show is "as of the last refresh", with
  `refreshed_at` where it matters (the staff console).
- **Payments.** The bank's daily file is imported with `bin/rails crateline:payments[file]`
  (`Credit::PaymentImport`): payments are added in one statement keyed by the bank's own reference, so
  a file imported twice adds nothing, and an invoice whose matched payments cover its total is marked
  `paid` in the same transaction. A payment that names no invoice of its customer is kept unmatched for
  credit control.
- **Holds** are `customers.status = 'on_hold'`, set and lifted by credit control in the staff console.
  Orders of a customer on hold are not invoiced until the hold is lifted (ADR 0007).

## Consequences

The API's customer view, the staff console's credit view and the statements show the same balance. A
payment imported during the day shows in the balance the next morning.
