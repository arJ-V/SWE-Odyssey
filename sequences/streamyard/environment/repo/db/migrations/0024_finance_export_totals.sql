-- Totals of an export per currency, so a run can be compared with the sinks.
ALTER TABLE finance_export_runs
    ADD COLUMN orders_gross   jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN refunds_total  jsonb NOT NULL DEFAULT '{}',
    ADD COLUMN daily_gross    jsonb NOT NULL DEFAULT '{}';
