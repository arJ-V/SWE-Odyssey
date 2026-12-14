-- Store-local daily totals (sy-daily). day is the store's local date (pkg/eventtime).
CREATE TABLE store_daily_totals (
    store_id    text NOT NULL REFERENCES stores (id),
    day         date NOT NULL,
    orders      integer NOT NULL DEFAULT 0,
    gross_minor bigint NOT NULL DEFAULT 0,
    updated_at  timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (store_id, day)
);
