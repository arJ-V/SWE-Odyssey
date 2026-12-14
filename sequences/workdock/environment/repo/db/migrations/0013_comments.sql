-- Task discussion (the comments extension, docs/adr/0011-comments-and-templates.md). A comment
-- belongs to one task; `project_id` is the task's, kept here so a project's comment counts are read
-- without the task table. Deleting a comment keeps its row, without its text, so the thread still
-- shows where it was; deleting the task or project takes its comments with it.
CREATE TABLE comments (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    project_id   uuid NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    task_id      uuid NOT NULL REFERENCES tasks (id) ON DELETE CASCADE,
    author_id    uuid NOT NULL REFERENCES directory.users (id),
    body         text NOT NULL CHECK (length(body) <= 4000),
    created_at   timestamptz NOT NULL DEFAULT now(),
    edited_at    timestamptz,
    deleted_at   timestamptz,
    deleted_by   uuid REFERENCES directory.users (id),
    CHECK ((deleted_at IS NULL) = (deleted_by IS NULL)),
    CHECK (deleted_at IS NOT NULL OR btrim(body) <> ''),
    CHECK (deleted_at IS NULL OR body = '')
);
CREATE INDEX comments_task ON comments (task_id, created_at, id);
CREATE INDEX comments_project ON comments (workspace_id, project_id) WHERE deleted_at IS NULL;

-- Who a comment mentions: one row per comment and person, made from the `@handle`s of its text
-- when it is written or edited (the handle as written, for showing it). A deleted comment mentions
-- nobody.
CREATE TABLE comment_mentions (
    comment_id   uuid NOT NULL REFERENCES comments (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    handle       text NOT NULL CHECK (handle ~ '^[a-z0-9]([a-z0-9._-]*[a-z0-9])?$'),
    position     integer NOT NULL CHECK (position >= 0),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, user_id)
);
CREATE INDEX comment_mentions_user ON comment_mentions (workspace_id, user_id, created_at DESC);

-- Reactions: a person's quick answer to a comment, one of a fixed set, at most once each. They go
-- with the comment: a deleted comment keeps none.
CREATE TABLE comment_reactions (
    comment_id   uuid NOT NULL REFERENCES comments (id) ON DELETE CASCADE,
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    user_id      uuid NOT NULL REFERENCES directory.users (id),
    reaction     text NOT NULL CHECK (reaction IN ('thumbsup', 'thumbsdown', 'eyes', 'check', 'heart', 'question')),
    created_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (comment_id, user_id, reaction)
);
