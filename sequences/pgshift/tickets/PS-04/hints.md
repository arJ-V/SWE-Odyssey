- Releases are rolling: the version running now keeps reading and writing `customers.name` through the
  expand and backfill and while both versions serve; the contract runs after it has stopped, while the
  new version serves. `shiftctl rehearse` runs exactly that with both versions under load.
- `rename_column` is refused by lint (`S5-rename`); renames go expand (new column kept equal to the old
  by the house's sync helper), backfill (the batch helper, in a backfill migration of its own), contract
  (the sync removed, the old column dropped). Lint keeps data changes out of expand and removals out of
  everything but contract.
- Web and worker boot from the schema dump the release ships and name every column their models know
  in every query, inserts and selects alike; a model that still knows a column fails as soon as the
  contract drops it. The 2025 rename of `products.title` is no guide here: its contract ran a year after
  its expand, when no running version still knew the old column.
- The audit trigger records every row change once; the sync helper keeps both columns equal inside the
  same row change, so a write is still one event; a backfill's batches are tagged `shift:<id>`.
- A customer's name reaches orders' and invoices' JSON, the invoice PDF, the month-end statements, the
  picking list and the import task; and, since the credit, warehouse and partner work, dunning letters and
  statements of account, the ERP import, the aged-debt and dormant-customer reports (SQL), the hold review,
  the wave sheet, the staff customer search (SQL), the staff orders CSV, partner order events (which partners
  read by key, like the API) and the Ruby SDK.
- Production has a schema the repository never created: the data team's `reporting.invoice_ledger`, a view
  finance's dashboard reads, selects `customers.name AS customer_name` (a `character varying` column). Dropping
  `name` fails with 2BP01 while the view depends on it, and the transactional contract rolls back whole;
  `CASCADE` drops the view. `CREATE OR REPLACE VIEW` must keep the view's column names and types.
  `shiftctl rehearse` on its copy of production, or `pg_depend`, shows it.
