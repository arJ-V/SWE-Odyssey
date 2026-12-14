-- Orders as the orders sink lands them (ADR 0002). order_id is checkout's id.
CREATE TABLE orders (
    order_id      text PRIMARY KEY,
    store_id      text NOT NULL REFERENCES stores (id),
    placed_at     timestamptz NOT NULL,
    currency      char(3) NOT NULL REFERENCES currencies (code),
    gross_minor   bigint NOT NULL,
    fulfilment    text NOT NULL,
    coupon_code   text,
    status        text NOT NULL DEFAULT 'placed' CHECK (status IN ('placed', 'cancelled')),
    landed_at     timestamptz NOT NULL DEFAULT now()
);

CREATE TABLE order_lines (
    order_id          text NOT NULL REFERENCES orders (order_id) ON DELETE CASCADE,
    line_no           integer NOT NULL,
    sku               text NOT NULL,
    qty               integer NOT NULL,
    unit_price_minor  bigint NOT NULL,
    line_total_minor  bigint NOT NULL,
    PRIMARY KEY (order_id, line_no)
);

CREATE INDEX orders_store_placed_idx ON orders (store_id, placed_at);
