-- Payment events (sy-payments), one row per payment id; the latest status wins.
CREATE TABLE payments (
    payment_id    text PRIMARY KEY,
    order_id      text NOT NULL,
    amount_minor  bigint NOT NULL,
    currency      char(3) NOT NULL REFERENCES currencies (code),
    method        text NOT NULL,
    status        text NOT NULL,
    occurred_at   timestamptz NOT NULL,
    landed_at     timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX payments_order_idx ON payments (order_id);
