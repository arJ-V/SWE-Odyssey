# Runbook: price lists

The buying team's price files become draft price lists that apply on their effective date (shift
0031-price-lists, ADR 0013, postmortem `2026-06-reprice-in-pence.md`).

## Import a file

`bin/rails 'imports:price_list[path/to/prices.csv,YYYY-MM-DD]'` with the effective date. Columns: `sku`,
`price` in **pounds** (`12.50`), and for a new product its `title` and `unit`. The task prints the new list's
reference (`PL-2026-10`, or `PL-2026-10-B` for a second list in a month) and its warnings.

## Review

`bin/rails 'imports:price_list_report[PL-2026-10,path/to/changes.csv]'` writes every change for the buying team.
Warnings list changes larger than the import's threshold either way; each must be confirmed by the buying team
before the effective date. If a whole file looks a hundred times off, the price column is in pence: withdraw
the draft and ask for a corrected file.

## Apply

`imports:apply_price_lists` runs daily at 05:00 and applies every draft whose date has come: prices change,
new products are added, and their audit events are written with the run's actor. Then run
`bin/rails crateline:reprice` to reprice draft orders at the new prices.

`bin/rails imports:price_lists` lists the lists, newest first, with their state.

## Withdraw a draft

There is no console screen for price lists. A draft that has not been applied has changed nothing; ask
engineering to remove it before its effective date. An applied list is corrected by a new list with the right
prices, never by editing products by hand.
