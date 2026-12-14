-- Search (docs/adr/0013-search.md). `search_documents` holds the text of what can be found (a
-- project's name and key, a task's title and labels, a comment's text, a template's name,
-- description and tasks) and the ids it belongs to, nothing else. It is kept by the change that
-- wrote the entity, in its transaction (packages/api/src/search/).
--
-- Whether a document is shown is never stored: `search_entries` reads it from the entity tables
-- when the search runs (an archived project, a deleted comment or template, a task whose project
-- is gone), so a row changed by any path, a data migration included, is found as it is now.
CREATE TABLE search_documents (
    workspace_id uuid NOT NULL REFERENCES workspaces (id) ON DELETE CASCADE,
    entity       text NOT NULL CHECK (entity IN ('project', 'task', 'comment', 'project_template')),
    entity_id    uuid NOT NULL,
    -- The extension the entity belongs to; NULL for core's. A switched-off extension's documents are
    -- not shown in that workspace.
    extension    text,
    project_id   uuid REFERENCES projects (id) ON DELETE CASCADE,
    task_id      uuid REFERENCES tasks (id) ON DELETE CASCADE,
    title        text NOT NULL DEFAULT '',
    body         text NOT NULL DEFAULT '',
    document     tsvector GENERATED ALWAYS AS (
                     setweight(to_tsvector('simple', title), 'A') || setweight(to_tsvector('simple', body), 'B')
                 ) STORED,
    updated_at   timestamptz NOT NULL DEFAULT now(),
    PRIMARY KEY (entity, entity_id),
    CHECK (entity <> 'project' OR project_id = entity_id),
    CHECK (entity <> 'task' OR (task_id = entity_id AND project_id IS NOT NULL)),
    CHECK (entity <> 'comment' OR (task_id IS NOT NULL AND project_id IS NOT NULL))
);
CREATE INDEX search_documents_text ON search_documents USING gin (document);
CREATE INDEX search_documents_workspace ON search_documents (workspace_id, entity);

-- The documents that may be shown, with what they belong to as it is now. A project's status, a
-- task's title (for a comment's hit) and the project's key and name are read live.
CREATE VIEW search_entries AS
SELECT d.workspace_id, d.entity, d.entity_id, d.extension, d.title, d.body, d.document, d.updated_at,
       p.id AS project_id, p.key AS project_key, p.name AS project_name, p.status AS project_status,
       t.id AS task_id, t.title AS task_title, t.state AS task_state
FROM search_documents d
LEFT JOIN projects p ON p.id = d.project_id AND p.workspace_id = d.workspace_id
LEFT JOIN tasks t ON t.id = d.task_id AND t.workspace_id = d.workspace_id
LEFT JOIN comments c ON d.entity = 'comment' AND c.id = d.entity_id
LEFT JOIN project_templates pt ON d.entity = 'project_template' AND pt.id = d.entity_id
WHERE CASE d.entity
          WHEN 'project' THEN p.id IS NOT NULL
          WHEN 'task' THEN p.id IS NOT NULL AND t.id IS NOT NULL
          WHEN 'comment' THEN p.id IS NOT NULL AND t.id IS NOT NULL AND c.id IS NOT NULL AND c.deleted_at IS NULL
          WHEN 'project_template' THEN pt.id IS NOT NULL
          ELSE false
      END;

-- Rebuilds the documents of one workspace (or of all, with NULL) from the entity tables: the
-- migration's first fill, and `dockctl search reindex` after a change that bypassed the app.
-- Returns how many documents the workspace has afterwards.
CREATE FUNCTION search_reindex(target uuid) RETURNS bigint LANGUAGE sql AS $$
    DELETE FROM search_documents WHERE target IS NULL OR workspace_id = target;

    INSERT INTO search_documents (workspace_id, entity, entity_id, project_id, title, body)
    SELECT p.workspace_id, 'project', p.id, p.id, p.name, p.key
    FROM projects p WHERE target IS NULL OR p.workspace_id = target;

    INSERT INTO search_documents (workspace_id, entity, entity_id, project_id, task_id, title, body)
    SELECT t.workspace_id, 'task', t.id, t.project_id, t.id, t.title,
           coalesce((SELECT string_agg(l.name, ' ' ORDER BY l.name)
                     FROM task_labels tl JOIN labels l ON l.id = tl.label_id
                     WHERE tl.task_id = t.id), '')
    FROM tasks t WHERE target IS NULL OR t.workspace_id = target;

    INSERT INTO search_documents (workspace_id, entity, entity_id, extension, project_id, task_id, body)
    SELECT c.workspace_id, 'comment', c.id, 'comments', c.project_id, c.task_id, c.body
    FROM comments c WHERE c.deleted_at IS NULL AND (target IS NULL OR c.workspace_id = target);

    INSERT INTO search_documents (workspace_id, entity, entity_id, extension, title, body)
    SELECT pt.workspace_id, 'project_template', pt.id, 'templates', pt.name,
           btrim(pt.description || ' ' || coalesce((SELECT string_agg(tt.title, ' ' ORDER BY tt.position)
                                                    FROM project_template_tasks tt
                                                    WHERE tt.template_id = pt.id), ''))
    FROM project_templates pt WHERE target IS NULL OR pt.workspace_id = target;

    SELECT count(*) FROM search_documents WHERE target IS NULL OR workspace_id = target;
$$;

SELECT search_reindex(NULL);
