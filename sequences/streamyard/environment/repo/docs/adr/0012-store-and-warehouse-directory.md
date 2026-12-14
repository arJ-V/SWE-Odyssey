# ADR 0012: The store and warehouse directory

Status: accepted (2025-09).

## Decision

Stores and warehouses are rows, not code: `stores` (id, name, city, country, time zone,
currency, opening and closing dates) and `warehouses` (our id, and `stock_code`, the code the stock
service uses for the warehouse). They change through ops steps. Processes read them through
`pkg/stores` (`Load`, `Zone`, `WarehouseByStockCode`) at start; nothing hard-codes a store's zone
or a warehouse's code. `streamctl stores list` and `streamctl warehouses list` show them.
