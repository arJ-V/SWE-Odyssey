-- Catalogue team: every day a list price changed, from the day-by-day price history.
--
-- A list price is one product in one region (price_history rows without an account; account
-- prices are agreed with each account and are not list prices). A change is a day whose
-- price differs from the same list price's previous day in price_history; the first day a price
-- appears is not a change. A price absent for some days and back again is compared with its last
-- day present, and gap_days says how long it was away. change_pct is relative to the previous
-- price and NULL when that was zero.
CREATE OR REPLACE VIEW marts.price_changes AS
WITH ordered AS (
    SELECT business_date,
           product_id,
           region,
           price,
           lag(price) OVER w AS previous_price,
           lag(business_date) OVER w AS previous_date
    FROM marts.price_history
    WHERE account_id IS NULL
    WINDOW w AS (PARTITION BY product_id, region ORDER BY business_date)
)
SELECT business_date,
       product_id,
       region,
       previous_price,
       price,
       price - previous_price AS change,
       round(100 * (price - previous_price) / nullif(previous_price, 0), 2) AS change_pct,
       date_diff('day', previous_date, business_date) AS gap_days
FROM ordered
WHERE previous_date IS NOT NULL AND price IS DISTINCT FROM previous_price;
