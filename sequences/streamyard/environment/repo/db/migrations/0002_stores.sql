-- The store directory (ADR 0012). Rows are maintained by ops steps; pkg/stores reads them.
CREATE TABLE stores (
    id         text PRIMARY KEY,
    name       text NOT NULL,
    city       text NOT NULL,
    country    char(2) NOT NULL,
    timezone   text NOT NULL,
    currency   char(3) NOT NULL REFERENCES currencies (code),
    opened_on  date NOT NULL,
    closed_on  date
);
