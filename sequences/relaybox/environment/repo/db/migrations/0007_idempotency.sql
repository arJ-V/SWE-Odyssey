-- Stored responses of idempotent rpcs (ADR 0005), kept 24 h of platform time.
CREATE TABLE idempotency_keys (
    key_id          text NOT NULL,
    rpc             text NOT NULL,
    request_id      text NOT NULL,
    tenant_id       text,
    -- the response, when the rpc's registry entry does not ask for it to be sealed
    response        bytea,
    -- the response sealed with pkg/sealbox, when it does (db/sealed.yaml)
    response_sealed bytea,
    created_at      timestamptz NOT NULL,
    expires_at      timestamptz NOT NULL,
    PRIMARY KEY (key_id, rpc, request_id)
);
