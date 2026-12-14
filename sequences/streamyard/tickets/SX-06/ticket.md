Pickers keep being sent to empty shelves because the dashboard has no live stock figures. The stock
service already publishes every warehouse's stock levels on `inventory.state`. Build the live stock
table from it:

- `stock_levels`, keyed by our warehouse id and SKU (`warehouse_id`, `sku`), with `on_hand` and
  `reserved` quantities and the time the level was taken (`as_of`);
- a SKU the stock service withdraws from a warehouse disappears from that warehouse;
- `GET /v1/warehouses/{id}/stock` on the read API serves it
  (`{"warehouse_id": ..., "count": n, "lines": [{"sku", "on_hand", "reserved", "as_of"}]}`);
- the consumer is `sy-stock`, group `stock-sink`.

Rotterdam's own system lists 1,412 SKU lines today. Our table must hold exactly the lines each
warehouse holds.

Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
