-- Boolean workspace switches by workspace id, for code that needs them on the server: "true" or "on"
-- is on; anything else is off.
CREATE VIEW workspace_flags AS
SELECT w.id AS workspace_id, s.key AS flag, (s.value IN ('true', 'on')) AS "on"
FROM legacy_settings s
JOIN workspaces w ON w.slug = s.workspace_slug;

-- Workspaces as the API names them: the display name saved on the settings page, unless it is blank.
CREATE VIEW workspace_directory AS
SELECT w.id, w.slug, coalesce(nullif(btrim(s.value), ''), w.name) AS name
FROM workspaces w
LEFT JOIN legacy_settings s ON s.workspace_slug = w.slug AND s.key = 'display_name';
