-- The activity log (docs/adr/0007-activity-log.md): who changed what in a workspace, and the values
-- before and after. Written by the command dispatcher for every command that declares
-- `"activity": "record"`, and by the few routes that change data; never by a command handler.
CREATE TABLE activity_events (
    id           bigserial PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    at           timestamptz NOT NULL DEFAULT now(),
    -- The person who made the request; NULL for the system (a data migration, a job).
    actor_id     uuid REFERENCES directory.users (id),
    -- The command id, or the route's action (tasks.create, members.role, ...).
    action       text NOT NULL,
    -- When the command ran as a step of another one (ext.run, ext.attempt): that command's id and
    -- the id it worked on (a macro run's macro).
    via          text,
    via_id       text,
    entity       text NOT NULL,
    entity_id    text,
    -- For entities kept as key and value (settings).
    key          text,
    before       jsonb,
    after        jsonb,
    -- The command's arguments.
    detail       jsonb
);
CREATE INDEX activity_workspace_at ON activity_events (workspace_id, at DESC, id DESC);
CREATE INDEX activity_entity ON activity_events (workspace_id, entity, entity_id);
