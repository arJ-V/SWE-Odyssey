-- What ops did through the console (`bin/dockctl ext ...`): one row per change, written by the
-- console itself, with the ticket it was done for.
CREATE TABLE ops_audit (
    id             bigserial PRIMARY KEY,
    at             timestamptz NOT NULL DEFAULT now(),
    actor          text NOT NULL,
    action         text NOT NULL,
    workspace_slug text NOT NULL,
    target         text,
    ticket         text,
    note           text
);
CREATE INDEX ops_audit_at ON ops_audit (at);
CREATE INDEX ops_audit_workspace ON ops_audit (workspace_slug, at);
