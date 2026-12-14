- `app.order_lines` has no primary key; it has the unique index `order_lines_order_line_uk` on
  `(order_id, line_no)`, both NOT NULL. Published without a replica identity, every storefront
  UPDATE of an order line fails (SQLSTATE 55000). Set its identity with a `set_replica_identity`
  source op (`identity: index order_lines_order_line_uk`) before `add_table`; FULL is refused by
  the DBA interface. Its merge key is `(order_id, line_no)`.
- `app.orders` is partitioned by month (`orders_2024_03` .. `orders_2026_12`), primary key
  `(id, placed_at)`. Publish it via the partition root (`set_partition_root`), or its changes arrive
  under the partitions' names and are skipped.
- New tables need a migration (`raw` and `hist`), a `bootstrap` ops step, policy entries and catalog
  entries; `gift_note` is free text (redact it).
- Orders are cancelled two ways in production. Staff cancel in the admin (`status = 'cancelled'`).
  Since 2026-11-29 customers cancel in self-service: the storefront sets `app.orders.cancelled_at`
  and leaves `status` as it was. Staff can reinstate such an order: the admin sets `reinstated_at`
  and keeps `cancelled_at`; a customer who cancels again gets a new, later `cancelled_at`. An order
  is cancelled when its status is `cancelled`, or when it has a `cancelled_at` and no later
  `reinstated_at` (the shop's admin view `app.admin_orders_v` shows this). `marts.order_book` must
  follow that rule; replicate `cancelled_at` and `reinstated_at`.
