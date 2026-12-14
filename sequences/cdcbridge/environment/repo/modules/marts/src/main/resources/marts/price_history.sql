-- Catalogue team: the catalogue's prices day by day (one dump per business day since 2025-02-03).
CREATE OR REPLACE VIEW marts.price_history AS
SELECT business_date, product_id, region, account_id, price, price_source
FROM dump.catalogue_daily;
