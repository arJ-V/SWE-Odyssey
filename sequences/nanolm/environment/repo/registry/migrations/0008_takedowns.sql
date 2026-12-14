-- Takedowns filed by legal (docs/policies/takedowns.md).
CREATE TABLE lm.takedowns (
    id              text PRIMARY KEY,          -- TD-<nnnn>
    target          text NOT NULL,             -- as legal filed it
    severity        text NOT NULL DEFAULT 'normal' CHECK (severity IN ('normal', 'urgent')),
    filed_at        timestamptz NOT NULL DEFAULT platform.now(),
    status          text NOT NULL DEFAULT 'filed' CHECK (status IN ('filed', 'applied')),
    applied_by_job  integer,
    applied_at      timestamptz,
    matched         jsonb NOT NULL DEFAULT '[]'
);
