ALTER TABLE orders ADD COLUMN customer_id text;
CREATE INDEX orders_customer_idx ON orders (customer_id) WHERE customer_id IS NOT NULL;
