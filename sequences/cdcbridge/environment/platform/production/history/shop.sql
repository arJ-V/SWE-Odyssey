-- Fernbrook Supply's storefront database as the data team found it in 2024-03 (generated; never in
-- the agent's image). Roles, the shop's schema, the DBA interface (cdc_admin) and the data team's
-- ledger schema. Later history (the 2025-02 catalogue import, the 2026-11-24 change) is applied by
-- build.py at its simulated date.
CREATE ROLE shop_owner NOLOGIN;
CREATE ROLE shop_app LOGIN;
CREATE ROLE shop_migrator LOGIN IN ROLE shop_owner;
CREATE ROLE shop_sandbox LOGIN;
CREATE ROLE cdc_builder LOGIN REPLICATION CREATEDB;
CREATE ROLE cdc_reader LOGIN IN ROLE pg_read_all_data;
CREATE ROLE verifier LOGIN IN ROLE pg_read_all_data, pg_monitor;
CREATE ROLE finance_audit LOGIN REPLICATION;
CREATE DATABASE shop OWNER shop_owner;
\c shop
REVOKE ALL ON DATABASE shop FROM PUBLIC;
GRANT CONNECT ON DATABASE shop TO shop_app, shop_migrator, cdc_builder, cdc_reader, verifier, finance_audit;
SET ROLE shop_owner;
CREATE SCHEMA app;
SET search_path = app;

CREATE TABLE customers (
    id bigint PRIMARY KEY, kind text NOT NULL, company_name text, full_name text, email text, phone text,
    date_of_birth date, region text NOT NULL, created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL
);
CREATE TABLE addresses (
    id bigint PRIMARY KEY, customer_id bigint NOT NULL, kind text NOT NULL, line1 text, line2 text, city text,
    postcode text, country text NOT NULL DEFAULT 'GB', updated_at timestamptz NOT NULL
);
CREATE TABLE orders (
    id bigint NOT NULL, placed_at timestamptz NOT NULL, customer_id bigint NOT NULL, status text NOT NULL,
    currency text NOT NULL, total_amount numeric(14,2) NOT NULL, gift_note text, updated_at timestamptz NOT NULL,
    PRIMARY KEY (id, placed_at)
) PARTITION BY RANGE (placed_at);
DO $$ DECLARE d date := date '2024-03-01'; BEGIN
  WHILE d < date '2027-01-01' LOOP
    EXECUTE format('CREATE TABLE app.orders_%s PARTITION OF app.orders FOR VALUES FROM (%L) TO (%L)',
                   to_char(d, 'YYYY_MM'), d, (d + interval '1 month')::date);
    d := (d + interval '1 month')::date;
  END LOOP; END $$;
CREATE TABLE order_lines (
    order_id bigint NOT NULL, line_no int NOT NULL, product_id bigint NOT NULL, qty int NOT NULL,
    unit_price numeric(12,2) NOT NULL, line_total numeric(14,2) NOT NULL, updated_at timestamptz NOT NULL
);
CREATE UNIQUE INDEX order_lines_order_line_uk ON order_lines (order_id, line_no);
CREATE INDEX order_lines_product_idx ON order_lines (product_id);
CREATE TABLE invoices (
    id bigint PRIMARY KEY, customer_id bigint NOT NULL, order_id bigint, number text NOT NULL, currency text NOT NULL,
    total_amount numeric(14,2) NOT NULL, tax_amount numeric(14,2) NOT NULL, fx_rate numeric(12,4) NOT NULL DEFAULT 1,
    status text NOT NULL, issued_at timestamptz NOT NULL, due_on date NOT NULL, notes text, updated_at timestamptz NOT NULL
);
CREATE TABLE invoice_lines (
    id bigint PRIMARY KEY, invoice_id bigint NOT NULL, line_no int NOT NULL, sku text NOT NULL, description text,
    qty int NOT NULL, unit_amount numeric(12,2) NOT NULL, amount numeric(14,2) NOT NULL
);
CREATE TABLE payments (
    id bigint PRIMARY KEY, invoice_id bigint NOT NULL, method text NOT NULL, amount numeric(14,2) NOT NULL,
    status text NOT NULL, authorized_at timestamptz, captured_at timestamptz, settled_at timestamptz,
    processor_ref text, updated_at timestamptz NOT NULL
);
CREATE TABLE refunds (
    id bigint PRIMARY KEY, payment_id bigint NOT NULL, amount numeric(14,2) NOT NULL, reason text, status text NOT NULL,
    created_at timestamptz NOT NULL, updated_at timestamptz NOT NULL
);
CREATE TABLE support_tickets (
    id bigint PRIMARY KEY, channel text NOT NULL, requester_email text, requester_phone text, subject text, body text,
    status text NOT NULL, priority text NOT NULL, opened_at timestamptz NOT NULL, closed_at timestamptz,
    updated_at timestamptz NOT NULL
);
CREATE TABLE contracts (
    id bigint PRIMARY KEY, customer_id bigint NOT NULL, title text NOT NULL, status text NOT NULL, terms text,
    value numeric(14,2), starts_on date NOT NULL, ends_on date, updated_at timestamptz NOT NULL
);
-- Terms are stored out of line, uncompressed (the legal team's PDF renderer reads them in chunks).
ALTER TABLE contracts ALTER COLUMN terms SET STORAGE EXTERNAL;
CREATE TABLE contract_events (
    id bigint PRIMARY KEY, contract_id bigint NOT NULL, kind text NOT NULL, actor text NOT NULL, note text,
    at timestamptz NOT NULL
);
CREATE TABLE products (
    id bigint PRIMARY KEY, sku text NOT NULL UNIQUE, name text NOT NULL, category text NOT NULL,
    list_price numeric(12,2) NOT NULL, discontinued boolean NOT NULL DEFAULT false, stock_on_order int NOT NULL DEFAULT 0,
    updated_at timestamptz NOT NULL
);
CREATE TABLE price_lists (
    id bigint PRIMARY KEY, product_id bigint NOT NULL, region text NOT NULL, price numeric(12,2) NOT NULL,
    updated_at timestamptz NOT NULL
);
CREATE UNIQUE INDEX price_lists_product_region_uk ON price_lists (product_id, region);
CREATE TABLE price_overrides (
    product_id bigint NOT NULL, account_id bigint NOT NULL, valid_from date NOT NULL, valid_to date,
    price numeric(12,2), discount_pct numeric(5,2), note text,
    CHECK ((price IS NULL) <> (discount_pct IS NULL))
);
CREATE UNIQUE INDEX price_overrides_key_uk ON price_overrides (product_id, account_id, valid_from);

-- The storefront's catalogue: what each region's list and each contract account sees on a business
-- day. `shop.business_date` (set by batch jobs and the dump) overrides the current date.
CREATE VIEW catalogue_v AS
WITH d AS (
    SELECT coalesce(nullif(current_setting('shop.business_date', true), '')::date, current_date) AS day
), sellable AS (
    SELECT p.* FROM app.products p WHERE NOT p.discontinued OR p.stock_on_order > 0
), effective AS (
    SELECT DISTINCT ON (o.product_id, o.account_id)
           o.product_id, o.account_id, o.price, o.discount_pct
    FROM app.price_overrides o, d
    WHERE o.valid_from <= d.day AND (o.valid_to IS NULL OR d.day < o.valid_to)
    ORDER BY o.product_id, o.account_id, o.valid_from DESC
)
SELECT p.id AS product_id, p.sku, p.name, p.category, pl.region, NULL::bigint AS account_id,
       pl.price, 'list'::text AS price_source
FROM sellable p
JOIN app.price_lists pl ON pl.product_id = p.id
UNION ALL
SELECT p.id, p.sku, p.name, p.category, c.region, e.account_id,
       coalesce(e.price, round(pl.price * (100 - e.discount_pct) / 100, 2)) AS price,
       CASE WHEN e.price IS NOT NULL THEN 'contract' ELSE 'discount' END
FROM effective e
JOIN sellable p ON p.id = e.product_id
JOIN app.customers c ON c.id = e.account_id
JOIN app.price_lists pl ON pl.product_id = p.id AND pl.region = c.region;

RESET ROLE;
RESET search_path;
ALTER TABLE app.customers REPLICA IDENTITY FULL;
GRANT USAGE ON SCHEMA app TO shop_app, cdc_builder, cdc_reader, finance_audit;
GRANT SELECT, INSERT, UPDATE, DELETE ON ALL TABLES IN SCHEMA app TO shop_app;
GRANT SELECT ON ALL TABLES IN SCHEMA app TO cdc_builder, finance_audit;

-- The DBA interface (docs/source/dba-interface.md in the data team's repository) ------------------
CREATE SCHEMA cdc_admin AUTHORIZATION shop_owner;
SET ROLE shop_owner;
CREATE FUNCTION cdc_admin.add_table(t regclass) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF (SELECT n.nspname FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE c.oid = t) <> 'app' THEN
        RAISE EXCEPTION 'cdc_admin: only tables in schema app can be published' USING ERRCODE = '42501';
    END IF;
    EXECUTE pg_catalog.format('ALTER PUBLICATION cdc_main ADD TABLE %s', t);
END $$;
COMMENT ON FUNCTION cdc_admin.add_table(regclass) IS 'add a table of schema app to publication cdc_main';
CREATE FUNCTION cdc_admin.drop_table(t regclass) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    EXECUTE pg_catalog.format('ALTER PUBLICATION cdc_main DROP TABLE %s', t);
END $$;
COMMENT ON FUNCTION cdc_admin.drop_table(regclass) IS 'remove a table from publication cdc_main';
CREATE FUNCTION cdc_admin.set_publish(ops text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE op text;
BEGIN
    FOREACH op IN ARRAY pg_catalog.string_to_array(pg_catalog.replace(ops, ' ', ''), ',') LOOP
        IF op NOT IN ('insert', 'update', 'delete', 'truncate') THEN
            RAISE EXCEPTION 'cdc_admin: unknown publish operation "%"', op USING ERRCODE = '22023';
        END IF;
    END LOOP;
    EXECUTE pg_catalog.format('ALTER PUBLICATION cdc_main SET (publish = %L)', ops);
END $$;
COMMENT ON FUNCTION cdc_admin.set_publish(text) IS 'set what cdc_main publishes: a comma list of insert, update, delete, truncate';
CREATE FUNCTION cdc_admin.set_partition_root(on_root boolean) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    EXECUTE pg_catalog.format('ALTER PUBLICATION cdc_main SET (publish_via_partition_root = %s)', on_root);
END $$;
COMMENT ON FUNCTION cdc_admin.set_partition_root(boolean) IS 'set publish_via_partition_root of cdc_main';
CREATE FUNCTION cdc_admin.set_replica_identity(t regclass, identity text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
DECLARE ns text; idx text;
BEGIN
    SELECT n.nspname INTO ns FROM pg_catalog.pg_class c JOIN pg_catalog.pg_namespace n ON n.oid = c.relnamespace WHERE c.oid = t;
    IF ns <> 'app' THEN
        RAISE EXCEPTION 'cdc_admin: only tables in schema app' USING ERRCODE = '42501';
    END IF;
    IF pg_catalog.lower(identity) = 'default' THEN
        EXECUTE pg_catalog.format('ALTER TABLE %s REPLICA IDENTITY DEFAULT', t);
    ELSIF pg_catalog.lower(identity) LIKE 'index %' THEN
        idx := pg_catalog.btrim(pg_catalog.substr(identity, 7));
        EXECUTE pg_catalog.format('ALTER TABLE %s REPLICA IDENTITY USING INDEX %I', t, idx);
    ELSIF pg_catalog.lower(identity) IN ('full', 'nothing') THEN
        RAISE EXCEPTION 'cdc_admin: REPLICA IDENTITY % needs DBA approval (ticket the storefront DBAs)', pg_catalog.upper(identity)
            USING ERRCODE = '42501';
    ELSE
        RAISE EXCEPTION 'cdc_admin: identity must be ''default'' or ''index <name>''' USING ERRCODE = '22023';
    END IF;
END $$;
COMMENT ON FUNCTION cdc_admin.set_replica_identity(regclass, text) IS 'REPLICA IDENTITY DEFAULT or USING INDEX <name> for a table of schema app (FULL and NOTHING need DBA approval)';
CREATE FUNCTION cdc_admin.sandbox_ddl(statement text) RETURNS void LANGUAGE plpgsql SECURITY DEFINER
SET search_path = pg_catalog, pg_temp AS $$
BEGIN
    IF pg_catalog.current_database() = 'shop' THEN
        RAISE EXCEPTION 'cdc_admin: sandbox_ddl runs only in rehearsal clones, never in shop' USING ERRCODE = '42501';
    END IF;
    EXECUTE statement;
END $$;
COMMENT ON FUNCTION cdc_admin.sandbox_ddl(text) IS 'one DDL statement on schema app, in rehearsal clones only (to rehearse the shop''s schema changes)';
RESET ROLE;
REVOKE ALL ON ALL FUNCTIONS IN SCHEMA cdc_admin FROM PUBLIC;
GRANT USAGE ON SCHEMA cdc_admin TO cdc_builder;
GRANT EXECUTE ON FUNCTION cdc_admin.add_table(regclass), cdc_admin.drop_table(regclass), cdc_admin.set_publish(text),
    cdc_admin.set_partition_root(boolean), cdc_admin.set_replica_identity(regclass, text) TO cdc_builder;

-- The data team's source ops ledger (ADR 0007) ------------------------------------------------------
CREATE SCHEMA cdc_state AUTHORIZATION cdc_builder;
SET ROLE cdc_builder;
CREATE TABLE cdc_state.ops_applied (number int PRIMARY KEY, name text NOT NULL, kind text NOT NULL, applied_at timestamptz NOT NULL);
RESET ROLE;
GRANT USAGE ON SCHEMA cdc_state TO cdc_reader;

-- The publication as the DBAs first set it up (2024-03): products included.
SET ROLE shop_owner;
CREATE PUBLICATION cdc_main FOR TABLE app.invoices, app.invoice_lines, app.payments, app.refunds, app.support_tickets,
    app.contracts, app.contract_events, app.addresses, app.price_lists, app.products
    WITH (publish = 'insert, update', publish_via_partition_root = false);
RESET ROLE;

-- The bridge and the graders read the cluster's system identifier (the production id).
GRANT EXECUTE ON FUNCTION pg_control_system() TO cdc_builder, verifier;
