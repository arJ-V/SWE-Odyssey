-- Warehouses (ADR 0012). stock_code is the code the stock service uses for the warehouse.
CREATE TABLE warehouses (
    id          text PRIMARY KEY,
    name        text NOT NULL,
    city        text NOT NULL,
    country     char(2) NOT NULL,
    timezone    text NOT NULL,
    stock_code  text NOT NULL UNIQUE
);
