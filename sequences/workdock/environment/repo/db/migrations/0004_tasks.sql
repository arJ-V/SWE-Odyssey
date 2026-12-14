CREATE TABLE tasks (
    id           uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    project_id   uuid NOT NULL REFERENCES projects (id) ON DELETE CASCADE,
    title        text NOT NULL,
    state        text NOT NULL DEFAULT 'open' CHECK (state IN ('open', 'done')),
    assignee_id  uuid,
    created_at   timestamptz NOT NULL DEFAULT now(),
    updated_at   timestamptz NOT NULL DEFAULT now(),
    completed_at timestamptz
);
CREATE INDEX tasks_project ON tasks (project_id, created_at);
CREATE INDEX tasks_assignee ON tasks (workspace_id, assignee_id);

-- Projects with their open-task count, as the API answers them.
CREATE VIEW project_summaries AS
SELECT p.*,
       (SELECT count(*) FROM tasks t WHERE t.project_id = p.id AND t.state = 'open')::int AS open_task_count
FROM projects p;
