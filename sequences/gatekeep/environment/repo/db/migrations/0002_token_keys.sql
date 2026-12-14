-- One active HMAC key per tenant signs its root tokens (ADR 0002). Old keys stay for the record.
CREATE TABLE gk.token_keys (
    tenant  text NOT NULL,
    kid     text NOT NULL,
    secret  bytea NOT NULL,
    active  boolean NOT NULL DEFAULT true,
    PRIMARY KEY (tenant, kid)
);

CREATE UNIQUE INDEX token_keys_one_active ON gk.token_keys (tenant) WHERE active;
