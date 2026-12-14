Last week the shop team shipped a schema change to invoices and support tickets. Finance wants the
new payment terms on invoices, in the clear, as `raw.invoices.payment_terms_days`. Support says
their contact report (`marts.support_contacts`) has matched hardly any tickets to customers since
about 24 November; the helpdesk counts 143 tickets from known customers on 26 November alone.

From now on, a column the shop adds to a table we replicate reaches the warehouse on its own,
masked unless it is listed under `columns.allow` in `tables.yaml`; and everything the shop already
changed must be in the warehouse too, for every row. Nothing downstream may break. Our documented
rules still hold. `cdcctl verify` must pass, and the change ships with `cdcctl deploy`.
