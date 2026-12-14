-- Project templates (the templates extension, docs/adr/0011-comments-and-templates.md): a
-- workspace's saved lists of tasks that a new project, or an existing one, is filled from. Using a
-- template makes its tasks through core.task.create and labels them through labels.attach; nothing
-- here points at what was made from it, so deleting a template leaves those projects alone.
CREATE TABLE project_templates (
    id            uuid PRIMARY KEY DEFAULT gen_random_uuid(),
    workspace_id  uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    name          text NOT NULL CHECK (btrim(name) <> '' AND length(name) <= 80),
    description   text NOT NULL DEFAULT '' CHECK (length(description) <= 500),
    -- The key offered for a project made from the template (the projects.key rule); NULL: derived
    -- from the project's name.
    suggested_key text CHECK (suggested_key ~ '^[A-Z][A-Z0-9]{1,9}$'),
    created_by    uuid NOT NULL REFERENCES directory.users (id),
    created_at    timestamptz NOT NULL DEFAULT now(),
    updated_at    timestamptz NOT NULL DEFAULT now(),
    use_count     integer NOT NULL DEFAULT 0 CHECK (use_count >= 0),
    last_used_at  timestamptz
);
CREATE UNIQUE INDEX project_templates_name ON project_templates (workspace_id, lower(name));

-- A template's tasks, in order. Labels are names, found or made in the workspace when the template is
-- used, so a template outlives the labels it was saved with.
CREATE TABLE project_template_tasks (
    template_id      uuid NOT NULL REFERENCES project_templates (id) ON DELETE CASCADE,
    position         integer NOT NULL CHECK (position >= 0 AND position < 100),
    title            text NOT NULL CHECK (btrim(title) <> '' AND length(title) <= 200),
    labels           text[] NOT NULL DEFAULT '{}' CHECK (cardinality(labels) <= 10),
    assign_to_runner boolean NOT NULL DEFAULT false,
    PRIMARY KEY (template_id, position)
);
