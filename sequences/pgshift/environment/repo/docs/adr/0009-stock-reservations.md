# ADR 0009: Warehouse: stock reservations

Status: accepted, February 2026

## Context

Some products (chilled lines, imports with long lead times) are held in limited stock. Twice in 2025 two
stores were both promised the last pallet, and the warehouse found out at picking.

## Decision

- `stock_levels` has a row for each product the warehouse stocks: cases `on_hand` and cases `reserved`
  by submitted orders. Products without a row are bought in to order and never run out.
- Submitting an order reserves its lines' cases of every stocked product
  (`Warehouse::Reservations.reserve`), in the same transaction as the order's own change. If any stocked
  product has fewer cases available than the order wants, the order is refused (422,
  `validation_failed`, naming the products) and stays a draft; nothing is reserved.
- Reservations of one product are serialized with the house lock (`Crateline::Locks`, ADR 0007), one
  lock per product, taken in product order, so two orders can never both take the last cases and two
  orders never wait on each other in a cycle.
- Picking gives reservations back (the warehouse's picking system lowers `on_hand` and `reserved`
  together), and so does cancelling a submitted order (`Warehouse::Reservations.release`).
- `stock_levels` is warehouse bookkeeping, not part of the audit trail.

## Consequences

A store learns at submit, not at picking, that a stocked line is short.
