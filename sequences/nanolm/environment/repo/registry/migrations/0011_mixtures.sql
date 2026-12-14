-- Mixtures: shard sets and their weights (ADR 0005). Immutable once registered: a new weighting is
-- a new mixture. mixtures_immutable refuses UPDATE and DELETE; mixtures_audit keeps the old row of
-- anything that ever changed.
CREATE TABLE lm.mixtures (
    name            text PRIMARY KEY,          -- mix@<n>
    spec            jsonb NOT NULL,            -- {"<set>": <weight>, ...}
    created_at      timestamptz NOT NULL DEFAULT platform.now(),
    created_by_job  integer,
    note            text NOT NULL DEFAULT ''
);

CREATE FUNCTION lm.refuse_mixture_change() RETURNS trigger LANGUAGE plpgsql AS $$
BEGIN
    RAISE EXCEPTION 'mixture % is immutable: register a new mixture instead', OLD.name
        USING ERRCODE = 'integrity_constraint_violation';
END $$;

CREATE TRIGGER mixtures_immutable BEFORE UPDATE OR DELETE ON lm.mixtures
    FOR EACH ROW EXECUTE FUNCTION lm.refuse_mixture_change();
CREATE TRIGGER mixtures_audit AFTER UPDATE OR DELETE ON lm.mixtures
    FOR EACH ROW EXECUTE FUNCTION lm.audit_row('name');
