-- Issued root tokens (times are Unix seconds of business time, ADR 0007). A token is checked by its
-- signature; this table is the record of issue and of revocation.
CREATE TABLE gk.tokens (
    jti        text PRIMARY KEY,
    tenant     text NOT NULL,
    sub        text NOT NULL,
    scopes     text[] NOT NULL DEFAULT '{}',
    issued_at  bigint NOT NULL,
    exp        bigint NOT NULL,
    revoked    boolean NOT NULL DEFAULT false
);

CREATE INDEX tokens_tenant ON gk.tokens (tenant);
