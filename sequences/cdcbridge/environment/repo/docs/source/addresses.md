# app.addresses

Owner in the data team: support. Customers' addresses.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | address id |
| `customer_id` | customer |
| `kind` | billing, delivery |
| `line1` | redacted |
| `line2` | redacted |
| `city` | town |
| `postcode` | redacted |
| `country` | ISO code |
| `updated_at` | last change |

Deletes: Customers remove addresses; the shop deletes the row.
