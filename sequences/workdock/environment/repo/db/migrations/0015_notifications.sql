-- Notifications (docs/adr/0012-notifications.md): what the app tells a person about what someone
-- else did, in the app's Inbox and in a daily digest by email. A notification is written in the
-- transaction of the change that caused it (packages/api/src/notifications/), so a change that is
-- rolled back, or a step of a command that is undone, tells nobody. `dockctl worker` sends the
-- digests.

-- Who follows a project. Watchers hear when it is archived or restored. People watch the projects
-- they create, and any other project they choose to.
CREATE TABLE project_watchers (
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    project_id   uuid NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (project_id, user_id)
);
CREATE INDEX project_watchers_user ON project_watchers (workspace_id, user_id);

-- A person's choices in one workspace. No row: every kind, and the daily digest.
CREATE TABLE notification_preferences (
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    digest       text NOT NULL DEFAULT 'daily' CHECK (digest IN ('daily', 'off')),
    -- Kinds the person does not want at all: none of them is written for them.
    muted        text[] NOT NULL DEFAULT '{}'
                 CHECK (muted <@ ARRAY['mention', 'assigned', 'comment', 'project_archived', 'project_restored',
                                       'role_changed']::text[]),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (workspace_id, user_id)
);

-- One digest email: to whom, for which workspace, when, and how many notifications it carried.
CREATE TABLE notification_digests (
    id           bigserial PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    recipient_id uuid NOT NULL REFERENCES directory.users (id),
    sent_at      timestamptz NOT NULL,
    message_id   text NOT NULL UNIQUE,
    items        integer NOT NULL CHECK (items > 0)
);
CREATE INDEX notification_digests_recipient ON notification_digests (workspace_id, recipient_id, sent_at DESC);

-- The notifications. A row reads like a message: the title and excerpt are what the task, project
-- or comment said when it was written, and are not rewritten when those change later. Read in the
-- app (`read_at`) or carried by a digest (`digest_id`); one that was read before the digest went out
-- is not mailed.
CREATE TABLE notification_outbox (
    id           bigserial PRIMARY KEY,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    recipient_id uuid NOT NULL REFERENCES directory.users (id),
    kind         text NOT NULL CHECK (kind IN ('mention', 'assigned', 'comment', 'project_archived', 'project_restored',
                                               'role_changed')),
    -- Who did it; NULL for the system.
    actor_id     uuid REFERENCES directory.users (id),
    -- The change, as the activity log names it: the command or route action, and its entity.
    action       text NOT NULL,
    entity       text NOT NULL,
    entity_id    uuid NOT NULL,
    -- Where it happened: the project (and its key, as it was) and the task, if any.
    project_id   uuid REFERENCES projects (id) ON DELETE CASCADE,
    project_key  text,
    task_id      uuid REFERENCES tasks (id) ON DELETE CASCADE,
    title        text NOT NULL CHECK (length(title) <= 200),
    excerpt      text NOT NULL DEFAULT '' CHECK (length(excerpt) <= 280),
    -- What else the kind needs to be told (a role change: the role before and after).
    detail       jsonb NOT NULL DEFAULT '{}',
    created_at   timestamptz NOT NULL DEFAULT now(),
    read_at      timestamptz,
    digest_id    bigint REFERENCES notification_digests (id) ON DELETE SET NULL,
    CHECK (actor_id IS NULL OR actor_id <> recipient_id),
    CHECK (kind NOT IN ('project_archived', 'project_restored') OR project_id IS NOT NULL),
    CHECK (kind NOT IN ('mention', 'assigned', 'comment') OR task_id IS NOT NULL)
);
CREATE INDEX notification_outbox_inbox ON notification_outbox (workspace_id, recipient_id, id DESC);
CREATE INDEX notification_outbox_unread ON notification_outbox (workspace_id, recipient_id) WHERE read_at IS NULL;
CREATE INDEX notification_outbox_unsent ON notification_outbox (created_at)
    WHERE read_at IS NULL AND digest_id IS NULL;
CREATE INDEX notification_outbox_entity ON notification_outbox (workspace_id, entity, entity_id);
