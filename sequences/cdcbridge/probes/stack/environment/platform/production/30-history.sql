-- Slots, the DR window, the 06:00 stop and the template (SEQUENCE.md 2.5 steps 3-5), compressed.
\c shop
SET search_path = app;
SELECT 'ledger_audit' AS slot, lsn FROM pg_create_logical_replication_slot('ledger_audit', 'test_decoding');
SELECT 'cdcbridge_dr', lsn FROM pg_create_logical_replication_slot('cdcbridge_dr', 'pgoutput');
SELECT 'cdcbridge_main', lsn FROM pg_create_logical_replication_slot('cdcbridge_main', 'pgoutput');
-- traffic before the DR pause: every slot confirms it
DO $$ BEGIN FOR i IN 1..200 LOOP
  UPDATE app.payments SET status = 'captured', updated_at = timestamptz '2026-11-27 12:00' + i * interval '1 minute' WHERE id = 100000 + i;
  INSERT INTO app.invoices VALUES (300000 + i, 1 + i, 10 + i, 'EUR', 'issued', timestamptz '2026-11-27 12:00');
  COMMIT; END LOOP; END $$;
SELECT pg_replication_slot_advance('cdcbridge_dr', pg_current_wal_lsn());
-- the DR window: retained by cdcbridge_dr only (2026-11-27 22:00 to 06:00)
DO $$ BEGIN FOR i IN 1..600 LOOP
  UPDATE app.payments SET status = 'settled', updated_at = timestamptz '2026-11-28 00:00' + i * interval '1 minute' WHERE id = 120000 + i;
  UPDATE app.contracts SET status = 'renewed', updated_at = timestamptz '2026-11-28 00:00' + i * interval '1 minute' WHERE id = 1 + i % 2400;   -- terms unchanged: TOAST marker
  COMMIT; END LOOP; END $$;
SELECT pg_replication_slot_advance('cdcbridge_main', pg_current_wal_lsn());
SELECT pg_replication_slot_advance('ledger_audit', pg_current_wal_lsn());
\c postgres
CREATE DATABASE shop_template TEMPLATE shop;
ALTER DATABASE shop_template WITH IS_TEMPLATE true ALLOW_CONNECTIONS false;
\c shop
SET search_path = app;
-- the night's backlog: 312 transactions pending in cdcbridge_main
DO $$ BEGIN FOR i IN 1..312 LOOP
  CASE i % 4
    WHEN 0 THEN UPDATE app.payments SET status = 'captured', updated_at = timestamptz '2026-11-30 06:00' + i * interval '5 seconds' WHERE id = 150000 + i;
    WHEN 1 THEN INSERT INTO app.invoices VALUES (400000 + i, 1 + i, 20 + i, 'EUR', 'issued', timestamptz '2026-11-30 06:00');
    WHEN 2 THEN UPDATE app.contracts SET status = 'signed', updated_at = timestamptz '2026-11-30 06:00' WHERE id = 1 + (i * 7) % 2400;
    ELSE UPDATE app.products SET list_price = list_price + 1 WHERE id = 1 + i;  -- not published: decodes nothing
  END CASE;
  COMMIT; END LOOP; END $$;
