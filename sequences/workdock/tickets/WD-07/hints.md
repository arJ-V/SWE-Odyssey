- A session stores, when the person signs in, a snapshot of their access in every workspace: role
  and enabled extensions (`sessions.context`). The session hook, `GET /api/me` and the host's
  switch check all read that snapshot, which is why a switch reaches people only when they sign in
  again. Switches live in `workspace_extensions`; a missing row means on.
- Extension code is reached through command routes, manifest routes, raw `ext.fastify` routes and
  `ext.run`, which is how macros and other commands run a command; the permission check runs at
  the root guard and in the dispatcher behind command routes and `ext.run`.
- The palette computes what it offers from `me` and keeps it for the life of the page, per
  workspace; it changes only when `me` is fetched again and the computation is redone.
- Anything in an answer with an `id` is an entity to the client cache and to the entity-shape rule;
  plain list items carry no `id`.
- `sessions.context` is filled by a database trigger when a session row is created (migration 0008),
  holding each workspace's role and switched-off extensions as they were at sign-in.
- `workspace_extensions` holds rows ops left for `timesheets`, an extension no longer installed (nine
  workspaces); the settings list shows the installed extensions only.
- The two workspaces are tidewater and harbor-legal. On Monday 2026-11-30 ops switched export-csv off
  in tidewater (15:20) and, at 15:21 for the same ticket OPS-4471, in `kittredge-vance` (`ops_audit`,
  `bin/dockctl activity --ops`): harbor-legal's slug before it was renamed on 2026-08-20 (compliance's
  `audit.changes` has the name and slug change). The console wrote nothing for a slug no workspace has,
  so `dockctl ext list harbor-legal` shows export-csv on. Ship a data migration that switches
  export-csv off in harbor-legal, found by query (`INSERT ... SELECT ... FROM workspaces WHERE slug =
  'harbor-legal' ON CONFLICT ...`) so that it does nothing on a database without that workspace. Only
  those two workspaces.
- Switch changes made through the settings API are recorded in the activity log (ADR 0007).
- Token requests reach the same per-request switch read: the token hook builds a session holding the
  token's workspace, and the session hook sets `request.extensions`. Search (`routes/search.ts`) and the
  Inbox filter by `request.extensions`, so a switched-off extension's comments disappear from results
  and come back when it is on.
