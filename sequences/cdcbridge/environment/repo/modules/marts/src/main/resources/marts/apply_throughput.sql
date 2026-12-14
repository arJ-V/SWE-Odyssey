-- Data platform: what the bridge applied per day and table.
--
-- Read from history (ADR 0009: one row per change received), by the day the bridge wrote the
-- change (_cdc_synced_at), so the figures describe the bridge's work, not the shop's traffic: a
-- backlog drained after a stop lands on the day it was drained. changes counts rows received;
-- transactions counts distinct commit positions (a transaction touching two tables counts in
-- both). Rows read by bootstrap or resync (_cdc_op 'r') are snapshot copies, not changes, and are
-- left out. first_write_at and last_write_at bound the bridge's writes of the day: a bridge that
-- runs continuously writes from just after midnight to just before, a scheduled sync only at its
-- times. Latency is not here: commit times are the source's clock and write times the bridge's,
-- and only `cdcctl lag` compares positions, which do not depend on either clock.
CREATE OR REPLACE VIEW marts.apply_throughput AS
WITH h AS (
    SELECT 'invoices' AS table_name, _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.invoices_changes
    UNION ALL
    SELECT 'invoice_lines', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.invoice_lines_changes
    UNION ALL
    SELECT 'payments', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.payments_changes
    UNION ALL
    SELECT 'refunds', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.refunds_changes
    UNION ALL
    SELECT 'support_tickets', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.support_tickets_changes
    UNION ALL
    SELECT 'contracts', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.contracts_changes
    UNION ALL
    SELECT 'contract_events', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.contract_events_changes
    UNION ALL
    SELECT 'addresses', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.addresses_changes
    UNION ALL
    SELECT 'price_lists', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.price_lists_changes
    UNION ALL
    SELECT 'products', _cdc_lsn, _cdc_op, _cdc_synced_at FROM hist.products_changes
)
SELECT CAST(_cdc_synced_at AS DATE) AS day,
       table_name,
       count(*) AS changes,
       count(DISTINCT _cdc_lsn) AS transactions,
       min(_cdc_synced_at) AS first_write_at,
       max(_cdc_synced_at) AS last_write_at
FROM h
WHERE _cdc_op <> 'r' AND _cdc_synced_at IS NOT NULL
GROUP BY 1, 2;
