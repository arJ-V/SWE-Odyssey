-- Signed-in sessions. `context` holds the person's access per workspace:
-- {"<workspace id>": {"role": "...", "disabled": ["<extension id switched off there>", ...]}}.
CREATE TABLE sessions (
    token_hash text PRIMARY KEY,
    user_id    uuid NOT NULL REFERENCES directory.users (id),
    context    jsonb NOT NULL DEFAULT '{}',
    created_at timestamptz NOT NULL DEFAULT now(),
    expires_at timestamptz NOT NULL
);
CREATE INDEX sessions_user ON sessions (user_id);
