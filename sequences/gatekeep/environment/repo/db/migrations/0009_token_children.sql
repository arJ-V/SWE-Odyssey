-- Children minted by POST /v1/tokens/child (local.rs): which parent, what was asked.
CREATE TABLE gk.token_children (
    jti          text PRIMARY KEY,
    parent_jti   text NOT NULL,
    tenant       text NOT NULL,
    scopes       text[] NOT NULL DEFAULT '{}',
    path_prefix  text,
    label        text,
    exp          bigint NOT NULL,
    revoked      boolean NOT NULL DEFAULT false
);

CREATE INDEX token_children_parent ON gk.token_children (parent_jti);
