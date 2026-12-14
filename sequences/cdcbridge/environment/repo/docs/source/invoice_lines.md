# app.invoice_lines

Owner in the data team: finance. Lines of invoices.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | line id |
| `invoice_id` | invoice |
| `line_no` | position |
| `sku` | product code |
| `description` | text |
| `qty` | quantity |
| `unit_amount` | numeric(12,2) |
| `amount` | numeric(14,2) |

Deletes: Deleted with their invoice.
