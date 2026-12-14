Support and finance want customers in the warehouse: `raw.customers`, every existing customer
included, kept current, with customers the shop deletes kept and marked deleted. Personal data must
never be readable in the warehouse: email, phone, full name and date of birth are masked, and so is
`company_name` wherever it is a person's trading name rather than a company's (hashed as a name, not
blanked). The masked email and phone must still match the ones we already keep for support tickets,
so `marts.support_contacts` can link each ticket to its customer (a `customer_id` column). Add
`marts.customer_360` with one row per customer: `customer_id`, `kind`, `company_name`, `orders`,
`invoiced_amount`, `open_tickets`.

Our documented rules still hold. `cdcctl verify` must pass, and the change ships with `cdcctl
deploy`.
