# Runbook: stock counts and replenishment

The warehouse counts stock fortnightly by aisle and records every change of stock as a movement (shifts
0034-stock-movements, 0035-stock-bins and 0036-stock-files, ADR 0009).

## Count

1. Print the blind count sheet: `bin/rails 'warehouse:count_sheet[A07]'` (one aisle) or without an argument (all
   aisles), or `GET /staff/stock/count_sheet`. It lists bins and products, not the expected quantities.
2. Counters fill in `sku,counted,bin`.
3. Check first: `CHECK=1 bin/rails 'warehouse:stock_count[path/to/count.csv,YYYY-MM-DD]'` reports the
   differences without applying them.
4. Import: the same without `CHECK`, or `POST /staff/stock/files`. Each difference becomes a `count` movement;
   the file is kept (`GET /staff/stock/files/:id`).

A large difference on one product is recounted before import, not corrected afterwards.

## Receipts, returns and write-offs

`POST /staff/stock/:product_id/receipts`, `.../returns`, `.../write_offs`, each with a quantity and a reference
or note. `GET /staff/stock/:product_id` shows a product's level, bin and recent movements.

## Replenishment

`bin/rails 'warehouse:replenishment[YYYY-MM-DD]'` (CSV on stdout) or `GET /staff/stock/replenishment`: the
products at or below their reorder level, with the cases to order. The buying team takes it on Tuesday and
Friday mornings. `GET /reports/stock_cover` shows weeks of cover for every stocked product.
