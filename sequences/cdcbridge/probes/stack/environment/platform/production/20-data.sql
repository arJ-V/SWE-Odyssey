-- About 60 MB of table data at the design's row counts (4.1). Deterministic.
SET search_path = app;
SELECT setseed(0.20261130);
INSERT INTO customers SELECT i, 'c' || i || '@example.com', '+3519' || lpad(i::text, 8, '0'), 'Customer ' || i,
  (ARRAY['eu','uk','us'])[1 + i % 3], timestamptz '2024-03-01' + i * interval '30 minutes' FROM generate_series(1, 38400) i;
INSERT INTO addresses SELECT i, 1 + i % 38400, i || ' Market St', 'City ' || (i % 300), 'PT' FROM generate_series(1, 51200) i;
INSERT INTO orders SELECT i, timestamptz '2024-03-01' + (i * interval '14 minutes'), 1 + i % 38400, (i % 9000) / 3.0, 'placed'
  FROM generate_series(1, 96000) i;
INSERT INTO order_lines SELECT 1 + i / 3, i % 3, 1 + i % 6200, 1 + i % 5, (i % 500) / 2.0 FROM generate_series(0, 300999) i;
INSERT INTO invoices SELECT i, 1 + i % 38400, (i % 20000) / 7.0, 'EUR', 'issued', timestamptz '2024-03-01' + i * interval '6 minutes'
  FROM generate_series(1, 212000) i;
INSERT INTO invoice_lines SELECT i, 1 + i / 2, 'SKU-' || (i % 6200), (i % 900) / 3.0 FROM generate_series(1, 300000) i;
INSERT INTO payments SELECT i, i, (i % 20000) / 7.0, 'settled', timestamptz '2024-03-02' + i * interval '6 minutes' FROM generate_series(1, 200000) i;
INSERT INTO refunds SELECT i, i * 7, 10.5, 'damaged' FROM generate_series(1, 9000) i;
INSERT INTO support_tickets SELECT i, 1 + i % 38400, 'c' || i || '@example.com', '+44' || i, 'ticket ' || i, 'open' FROM generate_series(1, 30000) i;
INSERT INTO contracts SELECT i, 1 + i % 38400, 'active',
  (SELECT string_agg(md5((i * 1000 + k)::text), ' ') FROM generate_series(1, 120 + (i % 150)) k),
  timestamptz '2024-04-01' + i * interval '1 hour' FROM generate_series(1, 2400) i;
INSERT INTO contract_events SELECT i, 1 + i % 2400, 'created', 'system', timestamptz '2024-04-01' + i * interval '1 hour' FROM generate_series(1, 6000) i;
INSERT INTO products SELECT i, 'SKU-' || i, 'Product ' || i, (i % 400) + 0.99 FROM generate_series(1, 6200) i;
INSERT INTO price_lists SELECT i, 1 + i % 6200, (ARRAY['eu','uk','us'])[1 + i % 3], (i % 400) + 0.49 FROM generate_series(1, 18600) i;
INSERT INTO price_overrides SELECT 1 + i % 6200, 1 + i % 900, date '2025-01-01' + (i % 300), NULL, (i % 300) + 0.25 FROM generate_series(1, 5000) i;
ANALYZE;
