# app.payments

Owner in the data team: finance. Card payments against invoices.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | payment id |
| `invoice_id` | invoice |
| `method` | card |
| `amount` | numeric(14,2) |
| `status` | authorized, captured, settled, failed |
| `authorized_at` | authorization |
| `captured_at` | capture (the processor's nightly capture run, from 03:00) |
| `settled_at` | settlement (the settlement run, 23:00 the next day) |
| `processor_ref` | processor reference (redacted) |
| `updated_at` | last change |

Deletes: Failed payments are purged by the shop after review.
