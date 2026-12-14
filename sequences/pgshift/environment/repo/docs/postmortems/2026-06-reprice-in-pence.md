# Postmortem: a price file in pence repriced draft orders a hundredfold (June 2026)

## Summary

The buying team's June price file came from a new spreadsheet template whose price column was in pence
(`1250`) instead of pounds (`12.50`). The import script of the time read it as pounds and set each changed
product's price to a hundred times its value, and `crateline:reprice` then repriced every draft order
containing one. Customers who opened their drafts saw cases at hundreds of pounds; nothing was invoiced,
because nothing had been submitted at the new prices before the prices were put back.

## Timeline (UTC)

- 05:00 The script loads the file and updates product prices directly; `crateline:reprice` queues a
  `RepriceOrderJob` per draft order.
- 05:20 The worker has repriced the drafts.
- 07:05 A customer calls support about a draft at over two thousand pounds for a case of rice.
- 07:25 Ordering for customer keys is paused at the load balancer; the order desk keeps working by phone.
- 08:10 The previous prices are restored from the audit trail of `products` (ADR 0005: products are audited
  by the app, every change with its before-values recoverable from the events); drafts repriced again.
- 08:30 Ordering reopened.

## Why

- The script trusted the file's format; it had no notion of a price that changed too much.
- Prices took effect the moment the file was read. There was no stage at which a person saw the change
  before customers did.

## What went well

- The audit trail had every product's previous price, with the script's actor, so the restore was exact.
- Submitted orders were not repriced: `Orders::Reprice` only touches drafts.

## Actions

- Price lists are imported as drafts and applied on their effective date
  (`app/services/imports/price_list.rb`, `app/services/imports/price_list_apply.rb`, shift 0031-price-lists,
  ADR 0013). The file's price column is documented as pounds.
- The import lists every change larger than a set share, either way, for the buying team to confirm
  (`bin/rails imports:price_list_report[reference,path]`).
- Runbook `price-lists.md` covers import, review and apply, and how to withdraw a draft.

## Lessons

A change customers will see should exist as data someone can look at before it takes effect.
