# app.products

Owner in the data team: catalogue. The product master.

Key: `id`.

| Column | Meaning |
|---|---|
| `id` | product id |
| `sku` | code |
| `name` | name |
| `category` | category |
| `list_price` | base price |
| `discontinued` | no longer sold |
| `stock_on_order` | units on order |
| `updated_at` | last change |

Deletes: Not deleted; discontinued instead. In the warehouse, refreshed by the nightly dump (ADR 0012).
