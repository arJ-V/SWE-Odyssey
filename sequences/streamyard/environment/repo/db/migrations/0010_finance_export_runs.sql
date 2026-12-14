-- Finance export runs (sy-finance-export, ADR 0011): one row per export of a day.
CREATE TABLE finance_export_runs (
    run_id        bigserial PRIMARY KEY,
    day           date NOT NULL,
    run_at        timestamptz NOT NULL DEFAULT now(),
    file_path     text NOT NULL,
    file_sha256   text NOT NULL,
    order_count   integer NOT NULL,
    refund_count  integer NOT NULL
);

CREATE INDEX finance_export_runs_day_idx ON finance_export_runs (day, run_at DESC);
