CREATE TABLE macros (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    name         text NOT NULL,
    steps        jsonb NOT NULL DEFAULT '[]',
    shared       boolean NOT NULL DEFAULT false,
    created_at   timestamptz NOT NULL DEFAULT now()
);
CREATE INDEX macros_workspace ON macros (workspace_id, user_id);

-- Extension switches per workspace. A missing row means on.
CREATE TABLE workspace_extensions (
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    extension_id text NOT NULL,
    enabled      boolean NOT NULL,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, extension_id)
);

-- Fills a new session's context: the person's role and the switches of every workspace they belong
-- to.
CREATE FUNCTION sessions_fill_context() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    NEW.context := coalesce((
        SELECT jsonb_object_agg(m.workspace_id::text, jsonb_build_object(
            'role', m.role::text,
            'disabled', coalesce((SELECT jsonb_agg(e.extension_id ORDER BY e.extension_id)
                                  FROM workspace_extensions e
                                  WHERE e.workspace_id = m.workspace_id AND NOT e.enabled), '[]'::jsonb)))
        FROM memberships m WHERE m.user_id = NEW.user_id), '{}'::jsonb);
    RETURN NEW;
END
$$;

CREATE TRIGGER sessions_fill_context BEFORE INSERT ON sessions
    FOR EACH ROW EXECUTE FUNCTION sessions_fill_context();
