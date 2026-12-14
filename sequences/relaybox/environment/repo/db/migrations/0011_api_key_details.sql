-- API keys as the console manages them (ADR 0011): what a key is for, and why it was revoked. The
-- last time a key authenticated is the API's own bookkeeping (api_key_usage, written by the auth
-- interceptor at most once a minute per key; no outbox row).
ALTER TABLE api_keys ADD COLUMN description text NOT NULL DEFAULT '';
ALTER TABLE api_keys ADD COLUMN revoke_note text NOT NULL DEFAULT '';
CREATE INDEX api_keys_tenant ON api_keys (tenant_id) WHERE revoked_at IS NULL;

CREATE TABLE api_key_usage (
    key_id       text PRIMARY KEY REFERENCES api_keys (id),
    last_used_at timestamptz NOT NULL,
    last_method  text NOT NULL
);
