-- Refunds, one row per refund event as sy-refunds receives it.
CREATE TABLE refunds (
    id           bigserial PRIMARY KEY,
    refund_id    text NOT NULL,
    order_id     text NOT NULL,
    amount_minor bigint NOT NULL,
    currency     char(3) NOT NULL REFERENCES currencies (code),
    reason_code  text NOT NULL REFERENCES reason_codes (code),
    created_at   timestamptz NOT NULL,
    landed_at    timestamptz NOT NULL DEFAULT now()
);

CREATE INDEX refunds_order_idx ON refunds (order_id);
