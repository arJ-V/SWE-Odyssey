Finance keeps confusing `customers.name` with the legal name. Rename the column to `trading_name`,
with no downtime.

From this release on, the API and partners' order events return `trading_name`, and still return `name`
with the same value for clients that have not moved; `PATCH /api/v1/customers/:id` and
`POST /api/v1/customers` accept either. Everything that shows a customer's name uses `trading_name`.
When the release is done, the `name` column is gone and nothing of the transition is left behind.

`shiftctl verify` must pass.
