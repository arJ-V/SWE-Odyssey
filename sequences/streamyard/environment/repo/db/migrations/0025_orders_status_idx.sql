CREATE INDEX orders_status_idx ON orders (status) WHERE status <> 'placed';

-- The API's SKU search (GET /v1/skus/{sku}/orders) reads lines by SKU.
CREATE INDEX order_lines_sku_idx ON order_lines (sku);
