-- Data platform: how current each raw table is, for the on-call dashboard.
--
-- One row per raw table: rows held, the newest bridge write among them (_cdc_synced_at, ADR
-- 0002 bookkeeping), and the newest business change the shop recorded (updated_at, or the
-- event's time, for tables that have one). behind_newest is minutes between the table's last
-- bridge write and the newest write to any table: a table far behind the others while the bridge
-- runs is quiet at the source, filtered out, or not being applied. raw.catalogue is the nightly dump's copy
-- (ADR 0012), not a streamed table: it has no bookkeeping, and its business day stands in.
--
-- Reads raw only, never meta (conventions): the bridge's own positions are `cdcctl status` and
-- `cdcctl lag`.
CREATE OR REPLACE VIEW marts.table_freshness AS
WITH t AS (
    SELECT 'raw.invoices' AS table_name, count(*) AS row_count, max(_cdc_synced_at) AS last_synced_at,
           max(updated_at) AS last_business_change
    FROM raw.invoices
    UNION ALL
    SELECT 'raw.invoice_lines', count(*), max(_cdc_synced_at), CAST(NULL AS TIMESTAMPTZ)
    FROM raw.invoice_lines
    UNION ALL
    SELECT 'raw.payments', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.payments
    UNION ALL
    SELECT 'raw.refunds', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.refunds
    UNION ALL
    SELECT 'raw.support_tickets', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.support_tickets
    UNION ALL
    SELECT 'raw.contracts', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.contracts
    UNION ALL
    SELECT 'raw.contract_events', count(*), max(_cdc_synced_at), max(at)
    FROM raw.contract_events
    UNION ALL
    SELECT 'raw.addresses', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.addresses
    UNION ALL
    SELECT 'raw.price_lists', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.price_lists
    UNION ALL
    SELECT 'raw.products', count(*), max(_cdc_synced_at), max(updated_at)
    FROM raw.products
    UNION ALL
    SELECT 'raw.catalogue', count(*), CAST(NULL AS TIMESTAMPTZ),
           CAST(max(business_date) AS TIMESTAMPTZ)
    FROM raw.catalogue
)
SELECT table_name,
       row_count,
       last_synced_at,
       last_business_change,
       date_diff('minute', last_synced_at, max(last_synced_at) OVER ()) AS behind_newest
FROM t;
