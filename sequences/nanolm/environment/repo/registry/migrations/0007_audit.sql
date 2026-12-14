-- The registry audit: old and new row of every change to an audited table. The reason comes from
-- the session setting nanolm.audit_reason (set by jobs and tools that change rows).
CREATE TABLE lm.registry_audit (
    id        bigserial PRIMARY KEY,
    tbl       text NOT NULL,
    row_key   text NOT NULL,
    op        text NOT NULL,
    old       jsonb,
    new       jsonb,
    at        timestamptz NOT NULL DEFAULT platform.now(),
    actor     text NOT NULL DEFAULT current_user,
    reason    text NOT NULL DEFAULT ''
);

CREATE FUNCTION lm.audit_row() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    INSERT INTO lm.registry_audit (tbl, row_key, op, old, new, reason)
    VALUES (TG_TABLE_NAME,
            COALESCE(to_jsonb(OLD) ->> TG_ARGV[0], to_jsonb(NEW) ->> TG_ARGV[0]),
            TG_OP,
            CASE WHEN TG_OP = 'INSERT' THEN NULL ELSE to_jsonb(OLD) END,
            CASE WHEN TG_OP = 'DELETE' THEN NULL ELSE to_jsonb(NEW) END,
            COALESCE(current_setting('nanolm.audit_reason', true), ''));
    RETURN NULL;
END $$;

CREATE TRIGGER slots_audit AFTER UPDATE OR DELETE ON lm.slots
    FOR EACH ROW EXECUTE FUNCTION lm.audit_row('name');
CREATE TRIGGER runs_audit AFTER UPDATE OR DELETE ON lm.runs
    FOR EACH ROW EXECUTE FUNCTION lm.audit_row('name');
