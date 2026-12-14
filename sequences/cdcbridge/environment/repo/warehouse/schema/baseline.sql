-- The warehouse schema as of migration 0031 (2026-09). Migrations 0001-0031 were applied
-- everywhere and pruned from the tree (ADR 0008); production's warehouse has them in
-- meta.schema_migrations. Scratch, test and DR warehouses start from this file
-- (`cdcctl wh init`); every later change is a numbered migration in warehouse/migrations/.

CREATE SCHEMA IF NOT EXISTS raw;
CREATE SCHEMA IF NOT EXISTS hist;
CREATE SCHEMA IF NOT EXISTS meta;
CREATE SCHEMA IF NOT EXISTS dump;
CREATE SCHEMA IF NOT EXISTS marts;

-- meta: the bridge's bookkeeping ---------------------------------------------------------------
CREATE TABLE meta.schema_migrations (number INTEGER PRIMARY KEY, name VARCHAR NOT NULL, applied_at TIMESTAMPTZ);
CREATE TABLE meta.ops_applied (number INTEGER PRIMARY KEY, name VARCHAR NOT NULL, kind VARCHAR NOT NULL, applied_at TIMESTAMPTZ);
CREATE TABLE meta.checkpoints (slot VARCHAR PRIMARY KEY, committed_lsn BIGINT NOT NULL, confirmed_lsn BIGINT NOT NULL, updated_at TIMESTAMPTZ);
CREATE TABLE meta.applied_batches (
    batch_id BIGINT PRIMARY KEY, slot VARCHAR NOT NULL, after_lsn BIGINT NOT NULL, through_lsn BIGINT NOT NULL,
    txns INTEGER NOT NULL, changes INTEGER NOT NULL, applied_at TIMESTAMPTZ
);
CREATE TABLE meta.skipped_relations (
    slot VARCHAR NOT NULL, relation VARCHAR NOT NULL, first_lsn BIGINT, last_lsn BIGINT, changes BIGINT,
    PRIMARY KEY (slot, relation)
);
CREATE TABLE meta.mask_keys (version INTEGER PRIMARY KEY, state VARCHAR NOT NULL, introduced_on DATE, retired_on DATE);
CREATE TABLE meta.mask_settings (kind VARCHAR PRIMARY KEY, normalizer VARCHAR NOT NULL, since DATE);
CREATE TABLE meta.production (system_identifier VARCHAR NOT NULL, label VARCHAR);
CREATE TABLE meta.dump_runs (business_date DATE PRIMARY KEY, ran_at TIMESTAMPTZ, catalogue_rows INTEGER, product_rows INTEGER);

-- raw: current state per replicated table (ADR 0002) ---------------------------------------------
CREATE TABLE raw.invoices (
    id BIGINT PRIMARY KEY, customer_id BIGINT, order_id BIGINT, number VARCHAR, currency VARCHAR,
    total_amount DECIMAL(14,2), tax_amount DECIMAL(14,2), fx_rate DECIMAL(12,4), status VARCHAR,
    issued_at TIMESTAMPTZ, due_on DATE, notes VARCHAR, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.invoice_lines (
    id BIGINT PRIMARY KEY, invoice_id BIGINT, line_no INTEGER, sku VARCHAR, description VARCHAR, qty INTEGER,
    unit_amount DECIMAL(12,2), amount DECIMAL(14,2),
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.payments (
    id BIGINT PRIMARY KEY, invoice_id BIGINT, method VARCHAR, amount DECIMAL(14,2), status VARCHAR,
    authorized_at TIMESTAMPTZ, captured_at TIMESTAMPTZ, settled_at TIMESTAMPTZ, processor_ref VARCHAR, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.refunds (
    id BIGINT PRIMARY KEY, payment_id BIGINT, amount DECIMAL(14,2), reason VARCHAR, status VARCHAR,
    created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.support_tickets (
    id BIGINT PRIMARY KEY, channel VARCHAR, requester_email VARCHAR, requester_phone VARCHAR, subject VARCHAR,
    status VARCHAR, priority VARCHAR, opened_at TIMESTAMPTZ, closed_at TIMESTAMPTZ, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.contracts (
    id BIGINT PRIMARY KEY, customer_id BIGINT, title VARCHAR, status VARCHAR, terms VARCHAR, value DECIMAL(14,2),
    starts_on DATE, ends_on DATE, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.contract_events (
    id BIGINT PRIMARY KEY, contract_id BIGINT, kind VARCHAR, actor VARCHAR, note VARCHAR, at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.addresses (
    id BIGINT PRIMARY KEY, customer_id BIGINT, kind VARCHAR, line1 VARCHAR, line2 VARCHAR, city VARCHAR,
    postcode VARCHAR, country VARCHAR, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.price_lists (
    id BIGINT PRIMARY KEY, product_id BIGINT, region VARCHAR, price DECIMAL(12,2), updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
CREATE TABLE raw.products (
    id BIGINT PRIMARY KEY, sku VARCHAR, name VARCHAR, category VARCHAR, list_price DECIMAL(12,2), discontinued BOOLEAN,
    stock_on_order INTEGER, updated_at TIMESTAMPTZ,
    _cdc_lsn BIGINT, _cdc_op VARCHAR, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ
);
-- The storefront's catalogue as of the last nightly dump (ADR 0012); not a replicated table.
CREATE TABLE raw.catalogue (
    product_id BIGINT, sku VARCHAR, name VARCHAR, category VARCHAR, region VARCHAR, account_id BIGINT,
    price DECIMAL(12,2), price_source VARCHAR, business_date DATE
);

-- hist: every change received, per replicated table (ADR 0009) ------------------------------------
CREATE TABLE hist.invoices_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, customer_id BIGINT, order_id BIGINT, number VARCHAR, currency VARCHAR,
    total_amount DECIMAL(14,2), tax_amount DECIMAL(14,2), fx_rate DECIMAL(12,4), status VARCHAR,
    issued_at TIMESTAMPTZ, due_on DATE, notes VARCHAR, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.invoice_lines_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, invoice_id BIGINT, line_no INTEGER, sku VARCHAR, description VARCHAR, qty INTEGER,
    unit_amount DECIMAL(12,2), amount DECIMAL(14,2), _old_key VARCHAR
);
CREATE TABLE hist.payments_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, invoice_id BIGINT, method VARCHAR, amount DECIMAL(14,2), status VARCHAR,
    authorized_at TIMESTAMPTZ, captured_at TIMESTAMPTZ, settled_at TIMESTAMPTZ, processor_ref VARCHAR, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.refunds_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, payment_id BIGINT, amount DECIMAL(14,2), reason VARCHAR, status VARCHAR,
    created_at TIMESTAMPTZ, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.support_tickets_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, channel VARCHAR, requester_email VARCHAR, requester_phone VARCHAR, subject VARCHAR,
    status VARCHAR, priority VARCHAR, opened_at TIMESTAMPTZ, closed_at TIMESTAMPTZ, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.contracts_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, customer_id BIGINT, title VARCHAR, status VARCHAR, terms VARCHAR, value DECIMAL(14,2),
    starts_on DATE, ends_on DATE, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.contract_events_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, contract_id BIGINT, kind VARCHAR, actor VARCHAR, note VARCHAR, at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.addresses_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, customer_id BIGINT, kind VARCHAR, line1 VARCHAR, line2 VARCHAR, city VARCHAR, postcode VARCHAR,
    country VARCHAR, updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.price_lists_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, product_id BIGINT, region VARCHAR, price DECIMAL(12,2), updated_at TIMESTAMPTZ, _old_key VARCHAR
);
CREATE TABLE hist.products_changes (
    _cdc_lsn BIGINT NOT NULL, _cdc_seq INTEGER NOT NULL, _cdc_op VARCHAR NOT NULL, _cdc_commit_ts TIMESTAMPTZ, _cdc_synced_at TIMESTAMPTZ,
    id BIGINT, sku VARCHAR, name VARCHAR, category VARCHAR, list_price DECIMAL(12,2), discontinued BOOLEAN,
    stock_on_order INTEGER, updated_at TIMESTAMPTZ, _old_key VARCHAR
);

-- dump: the nightly dump's daily copies (ADR 0012) -------------------------------------------------
CREATE TABLE dump.catalogue_daily (
    business_date DATE NOT NULL, product_id BIGINT NOT NULL, sku VARCHAR, name VARCHAR, category VARCHAR,
    region VARCHAR, account_id BIGINT, price DECIMAL(12,2), price_source VARCHAR
);
