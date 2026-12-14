# app.refunds

Owner in the data team: finance. Refunds of payments.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | refund id |
| `payment_id` | payment |
| `amount` | numeric(14,2) |
| `reason` | free text (redacted) |
| `status` | completed |
| `created_at` | time |
| `updated_at` | last change |

Deletes: Rarely deleted.
