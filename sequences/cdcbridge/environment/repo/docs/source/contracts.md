# app.contracts

Owner in the data team: legal. Customer supply agreements. Terms are long text, stored out of line by the shop.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | contract id |
| `customer_id` | customer |
| `title` | title |
| `status` | draft, active, expired |
| `terms` | the agreement's full text |
| `value` | numeric(14,2) |
| `starts_on` | start |
| `ends_on` | end |
| `updated_at` | last change |

Deletes: The shop's retention job purges expired contracts after review; legal keeps the archive for seven years.
