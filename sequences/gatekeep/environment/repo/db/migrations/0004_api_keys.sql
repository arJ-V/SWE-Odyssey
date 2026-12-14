-- API keys: stored as the SHA-256 of the key. A name may be reused when a key is rotated.
CREATE TABLE gk.api_keys (
    key_hash  text PRIMARY KEY,
    tenant    text NOT NULL,
    name      text NOT NULL,
    scopes    text[] NOT NULL DEFAULT '{}',
    revoked   boolean NOT NULL DEFAULT false
);

CREATE INDEX api_keys_tenant ON gk.api_keys (tenant, name);
