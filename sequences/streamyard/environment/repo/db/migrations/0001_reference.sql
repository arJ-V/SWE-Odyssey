-- Reference data: currencies and refund reason codes (rows come from db/seed/reference.sql).
CREATE TABLE currencies (
    code        char(3) PRIMARY KEY,
    minor_units smallint NOT NULL CHECK (minor_units BETWEEN 0 AND 3),
    name        text NOT NULL
);

CREATE TABLE reason_codes (
    code        text PRIMARY KEY,
    description text NOT NULL,
    refundable  boolean NOT NULL DEFAULT true
);
