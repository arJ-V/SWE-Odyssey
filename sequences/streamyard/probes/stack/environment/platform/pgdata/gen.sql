-- The probe's production history for Postgres (SEQUENCE.md 2.3, about 250k orders): synthetic,
-- deterministic, at the design's scale. pg_dump -Fc of schema sy gives the restored dump.
SELECT setseed(0.20261130);
CREATE SCHEMA sy;
SET search_path = sy;
CREATE TABLE stores (id int PRIMARY KEY, code text NOT NULL, zone text NOT NULL, opened date);
CREATE TABLE warehouses (id int PRIMARY KEY, code text NOT NULL, name text);
CREATE TABLE orders (id bigint PRIMARY KEY, order_ref text UNIQUE NOT NULL, store_id int REFERENCES stores,
  source text NOT NULL, currency char(3) NOT NULL, total_minor bigint NOT NULL, status text NOT NULL,
  occurred_at timestamptz NOT NULL, received_at timestamptz NOT NULL, topic_partition int, topic_offset bigint,
  customer_ref text, raw_event jsonb);
CREATE TABLE order_lines (order_id bigint REFERENCES orders, line_no int, sku text NOT NULL, qty int NOT NULL,
  unit_minor bigint NOT NULL, PRIMARY KEY (order_id, line_no));
CREATE TABLE order_promotions (order_id bigint REFERENCES orders, code text, discount_minor bigint,
  PRIMARY KEY (order_id, code));
CREATE TABLE refunds (id bigint PRIMARY KEY, refund_ref text NOT NULL, order_id bigint, amount_minor bigint,
  currency char(3), reason text, occurred_at timestamptz, topic_offset bigint);
CREATE TABLE payments (id bigint PRIMARY KEY, payment_ref text UNIQUE NOT NULL, order_ref text, method text,
  amount_minor bigint, currency char(3), captured_at timestamptz, psp_payload jsonb);
CREATE TABLE store_daily_totals (store_id int, day date, currency char(3), orders int, gross_minor bigint,
  PRIMARY KEY (store_id, day, currency));
CREATE TABLE dead_letters (id bigserial PRIMARY KEY, dlq_topic text, origin_topic text, origin_partition int,
  origin_offset bigint, reason text, error text, consumer text, dead_at timestamptz, value bytea);
CREATE TABLE replay_audit (id serial PRIMARY KEY, grp text, topic text, from_ts timestamptz, by_user text, at timestamptz);
CREATE TABLE finance_export_runs (id serial PRIMARY KEY, day date, rows int, sha256 text, at timestamptz);
CREATE TABLE ops_applied (number int PRIMARY KEY, name text NOT NULL, description text, applied_at timestamptz);
CREATE TABLE sink_offsets (grp text, topic text, partition int, next_offset bigint, PRIMARY KEY (grp, topic, partition));

INSERT INTO stores SELECT i, 'S' || (200 + i), (ARRAY['Europe/Lisbon','Europe/London','America/Chicago'])[1 + i % 3], date '2023-01-01' + i FROM generate_series(1, 60) i;
INSERT INTO warehouses SELECT i, 'W' || lpad(i::text, 2, '0'), 'warehouse ' || i FROM generate_series(1, 12) i;
INSERT INTO orders SELECT i, 'O-' || lpad(i::text, 7, '0'), 1 + (i % 60), (ARRAY['web','app','kiosk-json','pos'])[1 + i % 4],
  (ARRAY['EUR','GBP','USD'])[1 + i % 3], (random() * 20000)::bigint, (ARRAY['paid','shipped','cancelled','returned'])[1 + (i % 7) % 4],
  timestamptz '2026-10-01' + (i * interval '20 seconds'), timestamptz '2026-10-01' + (i * interval '20 seconds') + interval '2 seconds',
  i % 6, i / 6, 'C-' || (i * 7919 % 90000),
  jsonb_build_object('order_id', 'O-' || i, 'channel', (ARRAY['WEB','KIOSK','APP'])[1 + i % 3], 'device', md5(i::text),
    'note', substr(md5((i * 3)::text) || md5((i * 5)::text) || md5((i * 11)::text), 1, 40 + (i % 60)),
    'pad', (SELECT coalesce(string_agg(md5((i * 1000 + k)::text), ''), '') FROM generate_series(1, :pad / 32) k))
FROM generate_series(1, 250000) i;
INSERT INTO order_lines SELECT o, l, 'SKU-' || lpad(((o * l * 31) % 4000)::text, 5, '0'), 1 + (o + l) % 4, (random() * 5000)::bigint
FROM generate_series(1, 250000) o, generate_series(1, 3) l;
INSERT INTO order_promotions SELECT i, 'PROMO' || (i % 40), (random() * 500)::bigint FROM generate_series(1, 250000, 4) i;
INSERT INTO refunds SELECT i, 'R-' || (550000 + i), 1 + (i * 13) % 250000, (random() * 3000)::bigint, 'EUR', 'damaged',
  timestamptz '2026-10-02' + i * interval '4 minutes', i FROM generate_series(1, 18146) i;
INSERT INTO payments SELECT i, 'P-' || lpad(i::text, 8, '0'), 'O-' || lpad((1 + i % 250000)::text, 7, '0'), (ARRAY['card','cash','wallet'])[1 + i % 3],
  (random() * 20000)::bigint, 'EUR', timestamptz '2026-10-01' + i * interval '19 seconds',
  jsonb_build_object('psp', 'acme', 'auth', md5(i::text), 'risk', (random() * 100)::int)
FROM generate_series(1, 260000) i;
INSERT INTO store_daily_totals SELECT s, d::date, 'EUR', 100 + (s * 7) % 50, (random() * 1e6)::bigint
FROM generate_series(1, 60) s, generate_series(date '2026-10-01', date '2026-11-29', interval '1 day') d;
INSERT INTO dead_letters (dlq_topic, origin_topic, origin_partition, origin_offset, reason, error, consumer, dead_at, value)
SELECT 'dlq.orders-sink', 'orders.v2', 0, 1000 + i, 'undecodable', 'unexpected EOF', 'sy-orders', now(), decode(md5(i::text), 'hex')
FROM generate_series(1, 52) i;
INSERT INTO finance_export_runs (day, rows, sha256, at) SELECT d::date, 4000, md5(d::text), d + interval '3 hours'
FROM generate_series(date '2026-10-01', date '2026-11-29', interval '1 day') d;
INSERT INTO ops_applied SELECT i, lpad(i::text, 4, '0') || '_op_' || i, 'applied step ' || i, timestamptz '2025-06-01' + i * interval '9 days'
FROM generate_series(1, 41) i;
CREATE INDEX ON orders (store_id, occurred_at);
CREATE INDEX ON orders (customer_ref);
CREATE INDEX ON refunds (order_id);
CREATE INDEX ON payments (order_ref);
CREATE INDEX ON payments (captured_at);
