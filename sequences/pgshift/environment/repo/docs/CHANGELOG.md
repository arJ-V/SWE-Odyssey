# Changelog

## 2026

- 2026-11: the Ruby SDK is a gem, `crateline_client`, with typed errors, pages and a partner API reference
  (`sdk/ruby/`, ADR 0014). `shiftctl plan --explain` (each step's lock level, read from the migration),
  `shiftctl audit` and `shiftctl export status`.
- 2026-10: delivery slots: depots and the regions they serve (shift 0042-depots), van runs by weekday
  (0043-delivery-slots), each submitted order booked onto its run (0044-slot-bookings, 0047-slot-capacity),
  pick waves by depot (0045-wave-depots); `deliveries:book` and `deliveries:manifest`. The east depot.
- 2026-10: product categories (shift 0040-product-categories, index 0046-category-index); wave lines indexed
  by product (0041-wave-line-products).
- 2026-10: the staff console: customers admin, API keys issued, rotated and revoked with a key log (shift
  0039-api-key-events), credit limits, the order desk (phone orders, cancel, CSV export) (ADR 0011).
- 2026-10: partner order events: the `order_events` outbox, `bin/partner-feed`, signed deliveries, retries,
  redelivery and `GET /partner_events` (shifts 0037-partner-events, 0038-partner-deliveries, ADR 0010).
- 2026-10: stock count files and the blind count sheet (shift 0036-stock-files).
- 2026-09: stock bins, the pickers' walk and reorder levels; the replenishment list (shift 0035-stock-bins).
- 2026-08: staff reports: sales by week, aged debt, regions, stock cover, pick performance, product sales,
  dormant customers, each one snapshot on the replica, with CSV (ADR 0012).
- 2026-08: stock movements: every change of stock with its cause (shift 0034-stock-movements); pick waves and
  wave sheets (shift 0033-pick-waves).
- 2026-07: price lists as drafts applied on their date (shift 0031-price-lists, ADR 0013); the ERP customer
  import and on-stop export; unmatched payments worklist (shift 0032-unmatched-payments).
- 2026-06: dunning letters, the weekly run and statements of account (shift 0030-dunning-letters).
- 2026-05: credit holds recorded with reason and actor (shift 0029-credit-holds); the nightly hold review.
- 2026-04: `GET /invoices?overdue=true` (index on `due_on`, shift 0020-overdue-invoices).
- 2026-03: invoice PDF downloads are recorded (`invoices.downloaded_at`, shift 0019-invoice-downloads);
  the 2026 PDF layout behind `pdf_v2`.
- 2026-02: stock reservations: submitting an order reserves the cases of the products the warehouse
  stocks (shift 0018-stock-reservations, ADR 0009).
- 2026-01: invoice numbers unique (shift 0017-invoice-numbering, ADR 0007); `products.name` dropped
  (contract of 0012-product-title).

## 2025

- 2025-09: bank payments imported from the bank's daily file (`crateline:payments`, shift
  0016-bank-payments, ADR 0008).
- 2025-07: credit control's balance cache (`customer_balances`, refreshed nightly; shift
  0015-credit-balances, ADR 0008); `GET /customers/:id` shows `outstanding_cents`; the staff console's
  credit view and flag toggles (`/api/v1/staff`).
- 2025-06: customer credit limits (shift 0014-credit-limits).
- 2025-03: customer contacts (`contact_name`, `contact_phone`; shift 0013-customer-contacts).
- 2025-03: lists (`GET /orders`, `/invoices`, `/customers`) read the replica (ADR 0004).
- 2025-02: products' `name` becomes `title` (shift 0012-product-title: expand and backfill; the
  contract waits until the catalogue export moves).
- 2025-01: `Shift::SafeMigration`, the shift ledger and `shiftctl` (ADR 0001, 0002, 0003); products
  audited by the app (ADR 0005).

## 2024

- 2024-06: feature flags (ADR 0006); bulk cancel behind `bulk_cancel`.
- 2024-03: customer emails redacted in the audit trail.
- 2024-02: audit trail (ADR 0005).
- 2024-01: first version: customers, products, orders, invoices, API keys, jobs.
