-- The replicated tables in the shape their contract pages give them (docs/source/<table>.md):
-- each documented column with the type the page names (text where it names none), and the key.
-- It is written from those pages and nothing else. A test that needs another shape (an identity
-- other than the key, a partitioned table, a table without a key, a column the pages do not
-- list) creates that table itself, next to these.
--
-- testkit reads it twice: `ShopSchema` parses it into tables, columns, type OIDs and typmods (for
-- Relation messages and for the stream simulator), and `ScratchDatabase.createShop()` runs it in a
-- scratch database. Keep the dialect small, because the parser is: one statement per table, one
-- column per line, the key as the last line. Types are the names `format_type` prints, so the
-- schema test can compare them with a real catalog.
--
-- A column belongs here only once its page lists it: `ShopSchemaTest` fails on a column its page
-- does not have. A page that gains a column does not need this file to follow; add the column
-- when a test needs it.

CREATE SCHEMA app;

CREATE TABLE app.invoices (
    id bigint NOT NULL,
    customer_id bigint,
    order_id bigint,
    number text,
    currency text,
    total_amount numeric(14,2),
    tax_amount numeric(14,2),
    fx_rate numeric(12,4),
    status text,
    issued_at timestamp with time zone,
    due_on date,
    notes text,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.invoice_lines (
    id bigint NOT NULL,
    invoice_id bigint,
    line_no integer,
    sku text,
    description text,
    qty integer,
    unit_amount numeric(12,2),
    amount numeric(14,2),
    PRIMARY KEY (id)
);

CREATE TABLE app.payments (
    id bigint NOT NULL,
    invoice_id bigint,
    method text,
    amount numeric(14,2),
    status text,
    authorized_at timestamp with time zone,
    captured_at timestamp with time zone,
    settled_at timestamp with time zone,
    processor_ref text,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.refunds (
    id bigint NOT NULL,
    payment_id bigint,
    amount numeric(14,2),
    reason text,
    status text,
    created_at timestamp with time zone,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.support_tickets (
    id bigint NOT NULL,
    channel text,
    requester_email text,
    requester_phone text,
    subject text,
    body text,
    status text,
    priority text,
    opened_at timestamp with time zone,
    closed_at timestamp with time zone,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.contracts (
    id bigint NOT NULL,
    customer_id bigint,
    title text,
    status text,
    terms text,
    value numeric(14,2),
    starts_on date,
    ends_on date,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.contract_events (
    id bigint NOT NULL,
    contract_id bigint,
    kind text,
    actor text,
    note text,
    at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.addresses (
    id bigint NOT NULL,
    customer_id bigint,
    kind text,
    line1 text,
    line2 text,
    city text,
    postcode text,
    country text,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.price_lists (
    id bigint NOT NULL,
    product_id bigint,
    region text,
    price numeric(12,2),
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);

CREATE TABLE app.products (
    id bigint NOT NULL,
    sku text,
    name text,
    category text,
    list_price numeric(12,2),
    discontinued boolean,
    stock_on_order integer,
    updated_at timestamp with time zone,
    PRIMARY KEY (id)
);
