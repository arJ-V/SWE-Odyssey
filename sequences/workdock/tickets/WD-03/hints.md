- Extension code reaches data three ways: the `ctx` of an `ext.command` handler, the `ctx` of an
  `ext.route` handler, and `ext.contextFor(request)` in a raw `ext.fastify` route (the CSV export
  serves its files that way). All three are built by the extension host from the request; at the
  base every extension gets the whole data API.
- `ext.run(commandId, args, ctx)` looks the command up in the host's dispatch table and calls its
  handler with exactly the `ctx` it is given. `standup` creates its summary task by running
  `core.task.create` with its own `ctx`; `macros` runs every step of a macro that way, and a macro
  shared by someone else runs with a `ctx` for its author from `ext.contextAs`.
- What each extension really uses: `labels` reads tasks (to check the task it labels); the CSV
  export reads projects, tasks and the label list (it orders label names by it); `standup` reads
  tasks and members; `macros` only its macros.
- Manifests are copied verbatim into the generated registries (`bin/dockctl gen`), and the host
  checks every manifest against the schema in the shared package's `manifest.ts`, which allows no
  unknown field.
- Gate rules read the code as data with the TypeScript compiler API; existing rules show how a
  rule finds calls and prints findings.
- `export-csv` reads the workspace's label list in `extensions/export-csv/csv.ts`, and only when a task has
  labels: it needs `labels:read`, which an unlabelled project's CSV does not show. Extension code is
  every file of the extension's directory, not only `server.ts`.
- Six extensions at this point besides core: `comments` (its own data area, plus tasks, projects and,
  in its mention helper `extensions/comments/mentions.ts`, members) and `templates` (its own area,
  projects, tasks and, in `blueprint.ts`, labels) join labels, export-csv, standup and macros. Their
  areas need `comments:read|write` and `templates:read|write` (the request's list). Templates make
  tasks with `ext.run("core.task.create")` and labels with `ext.attempt("labels.create"|"labels.attach")`:
  a second caller whose targets must run with their own extension's access.
