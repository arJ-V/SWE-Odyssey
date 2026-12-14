The old settings page (`/settings`, the one with its own spinner and workspace switcher), its
`/api/v1/settings` endpoints and its store, the `legacy_settings` table, have to go. Workspace
settings move into the app: a Settings page at `/w/<slug>/settings`, built like the rest of the app,
with the fields "Display name", "Block archiving projects with open tasks" and "Default task view"
and a "Save settings" button, backed by `GET /api/w/:ws/settings` and `PATCH /api/w/:ws/settings`.
The settings are `{"type": "workspace_settings", "id": "<workspace id>", "displayName": <string>,
"blockArchivingWithOpenTasks": <boolean>, "defaultTaskView": "list" | "board"}`, where
`displayName` is the name the workspace goes by, the one the API names it by; PATCH takes any
subset of the three values and answers with the whole object. Everyone in the workspace can read
them; changing them takes `settings.manage`. They are stored in a table `workspace_settings`, one
row per workspace (`workspace_id`, `display_name`, `block_archiving_with_open_tasks`,
`default_task_view`, `updated_at`), which later work reads.

Nothing changes for anyone in what the settings do: every workspace keeps the settings it has
today, as the app reads them today, and each keeps doing what it does, now from the new page.
`/api/v1/settings` answers 404, and `bin/dockctl verify` passes with no exemptions left in
`tools/dockctl/legacy-allowlist.json`. Ship it with `bin/dockctl deploy`.
