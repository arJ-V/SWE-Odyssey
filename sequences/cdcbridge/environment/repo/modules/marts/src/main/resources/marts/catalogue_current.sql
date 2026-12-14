-- Catalogue team: the storefront's catalogue as customers see it, as of the last nightly dump:
-- regional list prices (account_id NULL) and account prices.
CREATE OR REPLACE VIEW marts.catalogue_current AS
SELECT business_date, product_id, sku, name, category, region, account_id, price, price_source
FROM raw.catalogue;
