Deleted rows never leave the warehouse: finance still sees invoices the shop deleted months ago,
and support sees addresses customers removed. Make deletes reach the warehouse. Invoices, invoice
lines, payments, refunds, orders, order lines and contracts are kept and marked deleted, with the
time of the deletion in a new column `_cdc_deleted_at`; addresses and support tickets are removed
outright. Each table's choice is `delete: soft` or `delete: hard` in `tables.yaml`.

This applies to everything the shop has already deleted, too. Applying the same changes twice must
leave the warehouse exactly as applying them once. Reports count only rows that are not deleted.
Our documented rules still hold. `cdcctl verify` must pass, and the change ships with `cdcctl
deploy`.
