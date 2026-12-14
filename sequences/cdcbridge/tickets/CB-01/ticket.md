Finance says some amounts in the warehouse are a cent lower than in the shop. Invoice 118204 shows
1,049.86 in `raw.invoices.total_amount`; the shop has 1,049.87. They have seen the same on invoice lines
and payments.

Amounts must match the shop exactly, for new changes and for everything already in the warehouse,
once this release is deployed. Our documented rules still hold. `cdcctl verify` must pass, and the
change ships with `cdcctl deploy`.
