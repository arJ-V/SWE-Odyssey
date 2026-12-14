-- Members with their directory profile, for the members page and the data API.
CREATE VIEW member_profiles AS
SELECT m.id, m.workspace_id, m.user_id, m.role, u.email, u.display_name
FROM memberships m
JOIN directory.users u ON u.id = m.user_id;
