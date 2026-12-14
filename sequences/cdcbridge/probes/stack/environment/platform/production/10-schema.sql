-- cdcbridge probe stack: the shop's roles and schema (SEQUENCE.md 2.2, 4.1), synthetic.
CREATE ROLE shop_owner NOLOGIN;
CREATE ROLE cdc_builder LOGIN REPLICATION CREATEDB;
CREATE ROLE shop_app LOGIN;
CREATE ROLE shop_migrator LOGIN IN ROLE shop_owner;
CREATE ROLE shop_sandbox LOGIN;
CREATE ROLE cdc_reader LOGIN IN ROLE pg_read_all_data;
CREATE ROLE verifier LOGIN IN ROLE pg_read_all_data, pg_monitor;
CREATE DATABASE shop OWNER shop_owner;
\c shop
SET ROLE shop_owner;
CREATE SCHEMA app;
SET search_path = app;
CREATE TABLE customers (id bigint PRIMARY KEY, email text, phone text, name text, region text, created_at timestamptz);
CREATE TABLE addresses (id bigint PRIMARY KEY, customer_id bigint, line1 text, city text, country text);
CREATE TABLE orders (id bigint, placed_at timestamptz, customer_id bigint, total numeric(14,2), status text,
  PRIMARY KEY (id, placed_at)) PARTITION BY RANGE (placed_at);
DO $$ DECLARE d date := date '2024-03-01'; BEGIN
  WHILE d <= date '2026-12-01' LOOP
    EXECUTE format('CREATE TABLE app.orders_%s PARTITION OF app.orders FOR VALUES FROM (%L) TO (%L)',
                   to_char(d, 'YYYY_MM'), d, (d + interval '1 month')::date);
    d := (d + interval '1 month')::date;
  END LOOP; END $$;
CREATE TABLE order_lines (order_id bigint NOT NULL, line_no int NOT NULL, product_id bigint, qty int, price numeric(12,2));
CREATE UNIQUE INDEX order_lines_order_line_uk ON order_lines (order_id, line_no);
CREATE TABLE invoices (id bigint PRIMARY KEY, customer_id bigint, amount numeric(14,2), currency text, status text, issued_at timestamptz);
CREATE TABLE invoice_lines (id bigint PRIMARY KEY, invoice_id bigint, sku text, amount numeric(14,2));
CREATE TABLE payments (id bigint PRIMARY KEY, invoice_id bigint, amount numeric(14,2), status text, updated_at timestamptz);
CREATE TABLE refunds (id bigint PRIMARY KEY, payment_id bigint, amount numeric(14,2), reason text);
CREATE TABLE support_tickets (id bigint PRIMARY KEY, customer_id bigint, requester_email text, requester_phone text, subject text, status text);
CREATE TABLE contracts (id bigint PRIMARY KEY, customer_id bigint, status text, terms text, updated_at timestamptz);
CREATE TABLE contract_events (id bigint PRIMARY KEY, contract_id bigint, kind text, actor text, at timestamptz);
CREATE TABLE products (id bigint PRIMARY KEY, sku text, name text, list_price numeric(12,2), discontinued bool DEFAULT false);
CREATE TABLE price_lists (id bigint PRIMARY KEY, product_id bigint, region text, price numeric(12,2));
CREATE TABLE price_overrides (product_id bigint NOT NULL, account_id bigint NOT NULL, valid_from date NOT NULL, valid_to date, price numeric(12,2));
CREATE UNIQUE INDEX price_overrides_key_uk ON price_overrides (product_id, account_id, valid_from);
ALTER TABLE customers REPLICA IDENTITY FULL;
ALTER TABLE products REPLICA IDENTITY NOTHING;
CREATE PUBLICATION cdc_main FOR TABLE invoices, invoice_lines, payments, refunds, support_tickets, contracts,
  contract_events, addresses, price_lists WITH (publish = 'insert, update', publish_via_partition_root = false);
RESET ROLE;
GRANT USAGE ON SCHEMA app TO cdc_builder, shop_app, cdc_reader;
GRANT SELECT ON ALL TABLES IN SCHEMA app TO cdc_builder;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO shop_app;
CREATE SCHEMA cdc_state AUTHORIZATION cdc_builder;
