-- API tokens (docs/adr/0009-api-tokens.md): a person's bearer credential for one workspace, for the
-- mobile app and for integrations. The bearer (`wdp_` and 40 characters) is shown once, when the
-- token is made; the table keeps its sha256 (`token_hash`) and its first twelve characters
-- (`prefix`), by which people recognise it. Nobody can read a bearer back from here.
CREATE TABLE api_tokens (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    name         text NOT NULL CHECK (btrim(name) <> '' AND length(name) <= 80),
    token_hash   text NOT NULL UNIQUE CHECK (token_hash ~ '^[0-9a-f]{64}$'),
    prefix       text NOT NULL CHECK (prefix ~ '^wdp_[A-Za-z0-9_-]{8}$'),
    -- Permission names (packages/shared/src/permissions.ts) the token may use, sorted.
    scopes       text[] NOT NULL CHECK (cardinality(scopes) > 0),
    -- The owner's role and the extensions switched off in the workspace when the token was made (the
    -- console's `tokens list` shows them).
    role         member_role NOT NULL,
    disabled     text[] NOT NULL DEFAULT '{}',
    created_at   timestamptz NOT NULL DEFAULT now(),
    -- NULL: the token does not expire.
    expires_at   timestamptz,
    last_used_at timestamptz,
    revoked_at   timestamptz,
    revoked_by   uuid REFERENCES directory.users (id),
    CHECK (expires_at IS NULL OR expires_at > created_at),
    CHECK ((revoked_at IS NULL) = (revoked_by IS NULL))
);
CREATE INDEX api_tokens_workspace_user ON api_tokens (workspace_id, user_id, created_at DESC);

-- The access log: every request made with a token, and every request to a command or an extension
-- route however it was authenticated. Who made it, how (`auth`, and the token), what it called (the
-- route as registered, and the path) and the status it was answered with. Written after the answer,
-- outside the request's transaction, so a refused or failed request is in it too.
CREATE TABLE access_log (
    id           bigserial PRIMARY KEY,
    at           timestamptz NOT NULL DEFAULT now(),
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    auth         text NOT NULL CHECK (auth IN ('session', 'token')),
    token_id     uuid REFERENCES api_tokens (id) ON DELETE SET NULL,
    method       text NOT NULL,
    route        text NOT NULL,
    path         text NOT NULL,
    status       integer NOT NULL,
    -- The client's User-Agent, cut to 200 characters: which app or script made the request.
    user_agent   text,
    CHECK (auth = 'token' OR token_id IS NULL)
);
CREATE INDEX access_log_workspace_at ON access_log (workspace_id, at DESC, id DESC);
CREATE INDEX access_log_token_at ON access_log (token_id, at DESC) WHERE token_id IS NOT NULL;
