-- Catalogue team: the catalogue's shape per category and region, for the range review.
--
-- Built on catalogue_current, the catalogue as customers see it, so the review and the
-- marketplace feed agree. List prices are the rows without an account; their spread is min,
-- median and max. account_prices counts the rows priced for one account, and accounts the
-- distinct accounts with any such price in the category and region: the more of them, the less
-- the list price says about what customers pay.
CREATE OR REPLACE VIEW marts.category_mix AS
SELECT business_date,
       category,
       region,
       count(DISTINCT product_id) FILTER (WHERE account_id IS NULL) AS products,
       min(price) FILTER (WHERE account_id IS NULL) AS min_list_price,
       median(price) FILTER (WHERE account_id IS NULL) AS median_list_price,
       max(price) FILTER (WHERE account_id IS NULL) AS max_list_price,
       count(*) FILTER (WHERE account_id IS NOT NULL) AS account_prices,
       count(DISTINCT account_id) AS accounts
FROM marts.catalogue_current
GROUP BY 1, 2, 3;
