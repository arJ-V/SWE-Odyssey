-- The development fixture (`bin/dockctl dev seed`): a sandbox workspace for working on the app
-- locally, on the directory's development accounts (dev.*@workdock.test). It is not production and
-- never ships: deploy does not load it, and nothing in production depends on it. Idempotent: fixed
-- ids, ON CONFLICT DO NOTHING. People missing from the directory are left out.
INSERT INTO workspaces (id, slug, name, created_at)
VALUES (md5('wd-dev-ws-sandbox')::uuid, 'sandbox', 'Sandbox', '2026-01-05T09:00:00Z')
ON CONFLICT DO NOTHING;

INSERT INTO memberships (id, workspace_id, user_id, role, created_at)
SELECT md5('wd-dev-membership-' || p.email)::uuid, md5('wd-dev-ws-sandbox')::uuid, u.id, p.role::member_role,
       '2026-01-05T09:00:00Z'
FROM (VALUES
    ('dev.owner@workdock.test', 'owner'),
    ('dev.admin@workdock.test', 'admin'),
    ('dev.member@workdock.test', 'member'),
    ('dev.member2@workdock.test', 'member'),
    ('dev.guest@workdock.test', 'guest')
) AS p (email, role)
JOIN directory.users u ON u.email = p.email
ON CONFLICT DO NOTHING;

INSERT INTO projects (id, workspace_id, key, name, status, archived_at, created_at)
SELECT md5('wd-dev-project-' || p.key)::uuid, md5('wd-dev-ws-sandbox')::uuid, p.key, p.name, p.status,
       CASE WHEN p.status = 'archived' THEN timestamptz '2026-02-02T10:00:00Z' END, '2026-01-05T09:30:00Z'
FROM (VALUES
    ('SITE', 'Website', 'active'),
    ('ONB', 'Onboarding', 'active'),
    ('ROAD', 'Roadmap', 'active'),
    ('OLD', 'Old experiments', 'archived')
) AS p (key, name, status)
WHERE EXISTS (SELECT 1 FROM workspaces WHERE id = md5('wd-dev-ws-sandbox')::uuid)
ON CONFLICT DO NOTHING;

-- Six tasks per project, every other one done, assigned round-robin to the non-guests.
INSERT INTO tasks (id, workspace_id, project_id, title, state, assignee_id, created_at, updated_at, completed_at)
SELECT md5('wd-dev-task-' || p.key || '-' || n)::uuid, p.workspace_id, p.id,
       (ARRAY['Write the brief', 'Sketch the layout', 'Review copy', 'Fix the footer', 'Check on mobile',
              'Ship it'])[n],
       CASE WHEN n % 2 = 0 THEN 'done' ELSE 'open' END,
       (SELECT m.user_id FROM memberships m WHERE m.workspace_id = p.workspace_id AND m.role <> 'guest'
        ORDER BY m.id OFFSET (n % 4) LIMIT 1),
       '2026-01-06T09:00:00Z', '2026-01-07T09:00:00Z',
       CASE WHEN n % 2 = 0 THEN timestamptz '2026-01-07T09:00:00Z' END
FROM projects p, generate_series(1, 6) AS n
WHERE p.workspace_id = md5('wd-dev-ws-sandbox')::uuid
ON CONFLICT DO NOTHING;

INSERT INTO labels (id, workspace_id, name, color)
SELECT md5('wd-dev-label-' || l.name)::uuid, md5('wd-dev-ws-sandbox')::uuid, l.name, l.color
FROM (VALUES ('bug', '#d1453b'), ('design', '#7c5cc4'), ('later', '#5f6368')) AS l (name, color)
WHERE EXISTS (SELECT 1 FROM workspaces WHERE id = md5('wd-dev-ws-sandbox')::uuid)
ON CONFLICT DO NOTHING;
