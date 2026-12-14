# app.invoices

Owner in the data team: finance. Invoices the storefront issues for orders and by hand.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | invoice id |
| `customer_id` | the buying customer |
| `order_id` | the order, if any |
| `number` | printed number |
| `currency` | GBP or EUR |
| `total_amount` | total including tax, numeric(14,2) |
| `tax_amount` | VAT, numeric(14,2) |
| `fx_rate` | rate to GBP at issue, numeric(12,4) |
| `status` | draft, issued, paid, void, credit |
| `issued_at` | issue time |
| `due_on` | due date |
| `notes` | free text from staff (redacted) |
| `updated_at` | last change |

Deletes: Draft invoices are sometimes deleted by the shop's admins.
