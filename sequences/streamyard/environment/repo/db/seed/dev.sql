-- Development fixtures for a sandbox database (`streamctl dev seed`). Never loaded into the
-- deployed environment: these ids do not exist there.
INSERT INTO stores (id, name, city, country, timezone, currency, opened_on) VALUES
    ('901', 'Dev Store', 'Leeds', 'GB', 'Europe/London', 'GBP', '2025-01-01')
ON CONFLICT (id) DO NOTHING;

INSERT INTO warehouses (id, name, city, country, timezone, stock_code) VALUES
    ('DEV1', 'Dev Warehouse', 'Leeds', 'GB', 'Europe/London', 'X99')
ON CONFLICT (id) DO NOTHING;

INSERT INTO fulfilment_channels (code, description) VALUES
    ('HOME_DELIVERY', 'Delivered to the customer''s address'),
    ('STORE_PICKUP', 'Collected at a store'),
    ('LOCKER', 'Collected from a parcel locker'),
    ('OTHER', 'Taken away at the till or kiosk')
ON CONFLICT (code) DO NOTHING;

INSERT INTO orders (order_id, store_id, placed_at, currency, gross_minor, fulfilment, source) VALUES
    ('DEV-0001', '901', '2025-06-02 10:00:00+00', 'GBP', 1250, 'OTHER', 'dev'),
    ('DEV-0002', '901', '2025-06-02 10:05:00+00', 'GBP', 4999, 'HOME_DELIVERY', 'dev')
ON CONFLICT (order_id) DO NOTHING;

INSERT INTO order_lines (order_id, line_no, sku, qty, unit_price_minor, line_total_minor) VALUES
    ('DEV-0001', 1, 'SKU-DEV01', 1, 1250, 1250),
    ('DEV-0002', 1, 'SKU-DEV02', 1, 4999, 4999)
ON CONFLICT DO NOTHING;
