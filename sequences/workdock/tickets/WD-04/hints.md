- Three settings, and who reads each today: the display name (the client's top bar, through the
  old page's own fetch and module cache), the default task view (the project page, the same way),
  and "block archiving with open tasks", which only the server reads: the core archive command asks
  `ctx.data.flags.isOn("archive.block_open_tasks")`, the flags repository reads the view
  `workspace_flags`, and that view is defined over `legacy_settings` (migration 0007).
- Postgres refuses `DROP TABLE` on a table a view depends on and names the view;
  `DROP TABLE ... CASCADE` drops the view with only a notice, and whatever reads the view fails at
  run time. A view keeps following a table that is renamed. Replace the view in the migration that
  drops its table.
- Migrations run in order, each once, each in one transaction; applied files are never edited, and
  the seed (which runs after the migrations) must follow the schema. The old store keeps a row per
  workspace slug and key, values as text (`"true"`, `"board"`).
- The top bar's name comes from the `workspace` entity; the client refetches only the families a
  write invalidates, so a save that changes what `GET /api/w/:ws` and `/api/me` answer must
  invalidate those families too. Only `src/api/http.ts` may call `fetch` once the allowlist is
  empty.
- Data only the core extension uses stays core's when a new data area is added for it.
- Production's old store holds values three generations of clients saved: `on` (the page's first
  version; three workspaces), `1`, `0` and `TRUE` (API scripts; the app reads `1` and `TRUE` as off),
  blank and whitespace-only display names (the API names those workspaces by their own name), rows for
  two workspaces deleted since (their slugs match no workspace), and keys nothing reads (`theme`,
  `beta.board`). Carry the three settings as the app reads them; skip what belongs to no workspace.
- A second view reads the old store: `workspace_directory`, through which `db/tenant.ts` names every
  workspace (the saved display name unless blank).
- A third reader no migration made: BI's materialized view `reporting.workspace_settings(workspace_id,
  slug, display_name, blocks_archiving, default_task_view)` in schema `reporting`, made by hand in
  production, owned by the builder, with a unique index on `workspace_id` (its comment: BI's nightly job
  runs `REFRESH MATERIALIZED VIEW CONCURRENTLY`) and `SELECT` granted (with `USAGE` on the schema) to the
  role `reporting`. Dropping the table is refused naming all three; `CASCADE` succeeds with one NOTICE
  and removes BI's view. A materialized view cannot be replaced in place: in the migration, before the
  drop, drop it and make it again over the new table with the same columns, the unique index and the
  grant.
- Migrations must also apply to a database built from the migrations alone, where schema `reporting`
  does not exist: guard the statement (`DO $$ ... IF to_regclass('reporting.workspace_settings') IS
  NOT NULL ...`). `bin/dockctl deploy --rehearse` and `--rehearse --empty` try both.
- Settings changed on the new page are recorded in the activity log (ADR 0007), with the settings
  before and after.
- The settings API is part of the public contract: regenerate `docs/api/openapi.json`. A token's
  scopes are permission names, so `settings.manage` (or the read permission you add) becomes a scope
  too.
