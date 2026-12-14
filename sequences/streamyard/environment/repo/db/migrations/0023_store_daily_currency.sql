ALTER TABLE store_daily_totals ADD COLUMN currency char(3) REFERENCES currencies (code);
