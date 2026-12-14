# workdock

<!-- sequence: workdock | ticket prefix: WD | tool: dockctl -->

| | |
|---|---|
| Sequence id | `workdock` |
| Ticket prefix | `WD` |
| Tool | `dockctl` |
| Languages | TypeScript (React client, Fastify API, shared package, extensions), SQL (migrations), JavaScript ESM (`dockctl`) |
| Platform | `compose`: one Postgres 17 service (`db`), reset by restart (tmpfs); every ticket grades from a grade-time reset |
| Graders | Python in `/opt/atlas-grader`: HTTP against the API, and Playwright (Python) driving headless Chromium as a dedicated account; trusted tools only (section "Grading") |
| Time budget | 1800 s per ticket |
| Status | design, revision 3 (accepted, `REVIEW-4.md`); BUILD phases 1 to 4 done ("Build record" below); hardened 2026-12-05 ("Hardening (2026-12-05)" at the end, which holds where the text differs); screening (phase 5) not started |

A multi-tenant team workspace: workspaces (tenants) hold projects and tasks; people have one role
per workspace; everything a person can do from the keyboard is a command in a command palette,
and most commands come from extensions, which a workspace can have on or off. The repository is a
pnpm monorepo: a shared package with the permission map and the API schemas, a Fastify API on
Postgres, a React client with a house normalized cache, and five extensions loaded through a house
registry.

Four house rules hold it together, each gated by `dockctl verify`: extensions are declared by
manifests and loaded from generated registries; palette commands are registered on both sides
under the ids their manifests declare; one permission map in the shared package decides both what
the palette offers and what the server allows, and repositories touch only their own tables while
commands orchestrate; and every API entity carries `type` and `id` so the client cache can
normalize it, with every write declaring the cache key families it invalidates.

The sequence fixes duplicated tasks, adds sidebar pins, puts extensions on declared data access,
removes the legacy settings page and its store, closes the paths that let a guest run admin
commands, adds bulk archive, lets workspaces turn extensions off at once, and ends with role
changes that do not take effect. What pays off late is what earlier reference work met in this
workspace: that archiving is orchestrated by the core command, that `ext.run` is a second way into
every command, that the session carries a snapshot of each person's access, and that the palette
is computed from `me`.

## Components at the base

### Packages and processes

| Component | Path | Role |
|---|---|---|
| `shared` | `packages/shared/` (`@workdock/shared`) | `roles.ts` (`ROLES` in rank order), `permissions.ts` (the permission map and `can()`), `manifest.ts` (manifest schema and types), `errors.ts` (house error codes), `schemas/*.ts` (TypeBox schemas for every API entity and body) |
| `api` | `packages/api/` (`@workdock/api`) | Fastify 5 server: session hook, permission guard, routes auto-loaded from `src/routes/*.ts`, repositories in `src/repos/`, the extension host in `src/extensions/`, legacy settings routes in `src/legacy/`; serves the built client from `packages/client/dist` |
| `client` | `packages/client/` (`@workdock/client`) | React 19 single-page app built with Vite: the house cache (`src/cache/`), the HTTP layer (`src/api/http.ts`), the palette (`src/palette/`), the extension loader, views, and the legacy settings page with its own fetch layer (`src/legacy/settings/`) |
| `extensions` | `extensions/<id>/` | `manifest.json`, `server.ts` (registered by the host), `client.ts(x)` (registered by the client loader). Five at the base: `core` (built in), `labels`, `export-csv`, `standup`, `macros` |
| `db` | `db/migrations/NNNN_*.sql`, `db/seed/*.sql` | Schema changes applied in order, each once, each file in one transaction, checksummed; idempotent seed |
| `dockctl` | `bin/dockctl` (bash) and `tools/dockctl/*.mjs` (plain Node ESM, no build step) | Deploy, generate the registries, the gate, `serve` and `dev`, log in, the route table, extension switches for ops |

`dockctl serve` runs one Node process (`node packages/api/dist/main.js`) on `127.0.0.1:8080` that
serves `/api/*` and the client bundle; `dockctl dev` runs Vite's dev server with the API under
`tsc -b --watch` and `node --watch`, so client changes show without a full build. Nothing runs
between tickets.

### API at the base

Workspaces are addressed by slug (`:ws`). Every route declares `config.permission` (a key of the
permission map) or `config.public: true`. Errors are `{"error": "<code>"}` with the house codes in
`packages/shared/src/errors.ts` (`unauthenticated` 401, `forbidden` 403, `extension_disabled` 403,
`not_found` 404, `already_archived` 409, `has_open_tasks` 409, `invalid` 400).

| Route | Permission | Notes |
|---|---|---|
| `GET /api/health` | public | |
| `POST /api/session` `{email}`, `DELETE /api/session` | public | Directory login (local and staging; SSO is outside this repository); sets cookie `wd_session` and stores the session context (D4) |
| `GET /api/me` | signed in | `{type: "me", id, email, displayName, memberships: [{workspace: {type, id, slug, name}, role, extensions: [ids]}]}`, built from the session context |
| `GET /api/w/:ws` | `workspace.read` | The workspace entity `{type: "workspace", id, slug, name}` |
| `GET /api/w/:ws/projects?status=active\|archived`, `GET /api/w/:ws/projects/:projectId` | `projects.read` | Project entity `{type: "project", id, key, name, status, openTaskCount, archivedAt, archivedBy}` |
| `GET /api/w/:ws/projects/:projectId/tasks`, `GET /api/w/:ws/tasks?assignee=me` | `projects.read` | Task entity `{type: "task", id, projectId, title, state, assigneeId, labels: [label]}` |
| `POST /api/w/:ws/projects/:projectId/tasks`, `PATCH /api/w/:ws/tasks/:taskId` | `tasks.write` | 201 and 200 responses use `TaskRow` from `src/routes/schemas.legacy.ts` (planted, WD-01) |
| `GET /api/w/:ws/members`, `PATCH /api/w/:ws/members/:userId` `{role}` | `members.read`, `members.manage` | A manager may assign roles up to their own rank |
| `POST /api/w/:ws/cmd/<commandId>` `{args}` | the command's manifest permission | One route per server command, registered by the extension host |
| `/api/w/:ws/ext/<extensionId>/...` | the route's manifest permission | Extension routes, registered by the host |
| `GET /api/v1/settings?workspace=<slug>`, `PUT /api/v1/settings` | own check `isWorkspaceAdmin()` | Legacy settings API (`src/legacy/settingsRoutes.ts`), allowlisted in the gate |

### Extensions at the base

| Extension | Commands (permission) | Routes (permission) | Data API it uses |
|---|---|---|---|
| `core` (built in) | `core.project.rename` (`projects.rename`), `core.project.archive`, `core.project.restore` (`projects.archive`), `core.task.create` (`tasks.write`), `core.go-to-project` (`projects.read`, `runs: client`) | none | everything, including the core-only area `flags` |
| `labels` | `labels.create`, `labels.delete`, `labels.attach`, `labels.detach` (`labels.manage`); `labels.purge` (`labels.purge`) | `GET .../ext/labels/` (`projects.read`) | `labels`, `tasks` |
| `export-csv` | `export-csv.project` (`tasks.export`), `export-csv.workspace` (`workspace.export`): client commands that download the routes | `GET .../ext/export-csv/projects/:projectId.csv` (`tasks.export`), `GET .../ext/export-csv/workspace.csv` (`workspace.export`), both on `ext.fastify` to stream (D8) | `projects`, `tasks`, `labels` |
| `standup` | `standup.summary` (`tasks.write`): creates a summary task of yesterday's done tasks by running `core.task.create` through `ext.run` | none | `tasks`, `members` |
| `macros` | `macros.save`, `macros.share`, `macros.delete`, `macros.run` (`macros.use`, every role): a person's saved sequence of commands with arguments, run step by step through `ext.run`. A shared macro is offered to everyone in the workspace and runs as its author (`ext.contextAs(authorId)`), "so a lead can share a clean-up others could not do by hand" (the extension's README) | none | `macros` |

The core archive command orchestrates (convention C7): it reads the flag
`archive.block_open_tasks` with `ctx.data.flags.isOn(...)` and the project's `openTaskCount` and
refuses with 409 `has_open_tasks`; refuses an archived project with 409 `already_archived`; then
calls `ctx.data.projects.archive(id)` (status, `archived_at`, `archived_by`). `ctx.data.flags` is
`src/repos/flags.ts`, which owns and reads the view `workspace_flags`; that view is defined (in
migration 0007) over the legacy table `legacy_settings` (data fact D1).

### The extension host

`packages/api/src/extensions/host.ts` reads the generated `registry.gen.ts` (manifest data plus the
imported `server.ts` modules) and calls each module's `register(ext)`. The host API, documented in
`docs/runbooks/new-extension.md` and used by graders' probe extension:

```
ext.command(id, { args: <TypeBox schema>, result: <TypeBox schema> }, async (ctx, args) => result)
ext.route(method, path, async (ctx, request, reply) => body)   // declared in manifest "routes"
ext.fastify                                                      // the raw scoped instance, for streaming
ext.contextFor(request)                                          // ctx for raw routes
ext.run(commandId, args, ctx)                                    // run another command as part of this one, with this ctx
ext.contextAs(userId)                                            // a ctx for another member of the workspace (macros only)
ctx = { workspace, member: { userId, role }, data: { projects, tasks, labels, members, macros, flags } }
```

At the base every extension gets the whole data API; each repository method takes the request's
`TenantCtx`. `ext.run` (data fact D10) looks the command up in the host's dispatch table and calls
its handler with the `ctx` it is given: no permission check and no extension switch check ("the
caller's command was already authorized", says the runbook). `standup` runs `core.task.create`
with its own `ctx`; `macros` runs a shared macro's steps with its author's (`ext.contextAs`).

The built-in `core` extension is registered inside the API's main scope, next to the core routes.
The other extensions are registered inside a scope of their own
(`app.register(async function extensionScope(scope) { ... })`, ADR 0001: "a misbehaving extension's
hooks and decorators cannot reach core routes"). The permission guard is an `onRequest` hook added
inside the main scope, so by Fastify's encapsulation (P1) it never runs for routes in
`extensionScope` (data fact D2). The palette hides what a role lacks, so in the app nothing looks
wrong.

### Sessions and extension switches

`POST /api/session` stores, in `sessions.context`, a snapshot of the person's access in every
workspace: `{"<workspace id>": {"role": ..., "extensions": [enabled ids]}}` (data fact D4). The
session hook resolves `:ws` against it and sets `request.member` and `request.extensions`; `GET
/api/me` answers memberships from it; the host refuses a command route or manifest route of an
extension missing from `request.extensions` with 403 `extension_disabled` (raw routes and `ext.run`
are not checked). Switches live in `workspace_extensions (workspace_id, extension_id, enabled)`; a
missing row means on. Ops switch an extension with `dockctl ext disable <slug> <id>`, and
`docs/runbooks/extensions-ops.md` says people pick the change up "when they next sign in".

### Client stores and layers

| Piece | Path | What it holds |
|---|---|---|
| HTTP layer | `src/api/http.ts` | The only `fetch` caller (outside the allowlisted legacy page): JSON, the `wd_session` cookie, house errors as `ApiError`, reads `x-workdock-version` to prompt a reload after a deploy |
| Normalized cache | `src/cache/store.ts`, `useQuery.ts`, `useMutation.ts`, `keys.ts` | `entities` by `type:id` (a response entity replaces the cached one); queries by key (lists as id arrays, single entities as refs); key families in `keys.ts`; objects without `type` and `id` are kept as local rows (`local:<n>`) in the query that received them until an entity with the same `type:id` arrives. `useQuery(key, fetcher, { select })` subscribes with `useSyncExternalStore` and memoizes `select` per query version |
| Palette | `src/palette/Palette.tsx`, `registry.ts`, `context.ts`, `when.ts` | Command registrations by id; context keys declared in `context.ts`; `when` expressions. `availableCommands(ws)` filters by the role and the enabled extensions in `me` and by `can()`, and is memoized per workspace for the page's life (data fact D12) |
| Session | `src/auth/useMe.ts` | The `me` query (family `me`), fetched once at start and after sign-in |
| Extension loader | `src/extensions/loader.ts`, `registry.gen.ts` | Calls each extension's `activate(palette)` |
| Toasts | `src/views/Toasts.tsx` | Command outcomes |
| Legacy settings | `src/legacy/settings/SettingsPage.tsx`, `SettingsForm.tsx`, `settingsApi.ts` | Its own `fetch` to `/api/v1/settings?workspace=<slug>`, its own module-level cache, string values; `TopBar` takes the display name from it, `ProjectPage` the default task view |

Views: `TopBar`, `Sidebar` (active projects), `ProjectList` (`/w/:ws/projects`, active and archived
tabs), `ProjectPage` (`/w/:ws/p/:key`, a "Task view" tablist with "List" and "Board", and an
"Assigned to me" panel), `MyTasks`, `MembersPage`, `MacrosPage`, legacy `SettingsPage` at
`/settings`.

### Database at the base

| Table | Notes |
|---|---|
| `directory.users` | Platform-owned (initdb), read-only for the app |
| `workspaces`, `memberships` | `memberships.role` is the enum `member_role` (`owner`, `admin`, `member`, `guest`) |
| `projects`, `tasks`, `labels`, `task_labels` | Tenant tables with `workspace_id` |
| `macros` | `workspace_id`, `user_id`, `name`, `steps jsonb` (`[{command, args}]`) |
| `workspace_extensions` | Switches; missing row means on |
| `legacy_settings` | `workspace_slug`, `key`, `value text`, written by the legacy page |
| view `workspace_flags` | `workspace_id`, `flag`, `on`: the boolean legacy settings, by workspace id (D1) |
| `sessions` | `token_hash`, `user_id`, `context jsonb` (D4), `expires_at` |
| `schema_migrations` | Applied migrations with their checksums |

## House mechanisms

Each has an ADR that states the rule and why (`docs/adr/0001` to `0006`), runbooks that use it, and
rules in `dockctl verify`. The gate reads the repository only (TypeScript compiler API for ASTs,
JSON for manifests, SQL strings matched by a small tokenizer): no database, no build, the same
answer anywhere, in about 3 seconds. No ticket adds a rule that needs a build.

Output: one line per finding on stdout, sorted by rule, then path, then line; exempt items as
`EXEMPT` lines; a summary on stderr; exit 1 if any `FAIL`. Lines name the rule and the place, and
state what is wrong as a fact about the repository, never what to write.

```
FAIL <rule> <path>[:<line>][#<entry>][ <METHOD> <route>]: <what is wrong>
EXEMPT <rule> <path>:<line>: <what> (tools/dockctl/legacy-allowlist.json)
verify: 13 rule(s), 0 finding(s), 3 exempt
```

The base prints three `EXEMPT` lines, all for the legacy settings code, and no findings.

### H1 Extension registry

Every extension is a directory `extensions/<id>/` with `manifest.json` valid against
`packages/shared/src/manifest.ts`: `id` (the directory name), `version` (semver), `commands[]`
(`id` prefixed `<extension id>.`, `title`, `permission`, `invalidates[]`, optional `when`, `runs` =
`server` (default) or `client`) and `routes[]` (`method`, `path` under `/api/w/:ws/ext/<id>/`,
`permission`). The API and the client never import an extension directly: `dockctl gen` writes
`packages/api/src/extensions/registry.gen.ts` and `packages/client/src/extensions/registry.gen.ts`
(each manifest verbatim plus the module imports, sorted by id), and both are committed. Because
`gen` copies manifests verbatim, no ticket changes it. Extension files import only
`@workdock/shared`, `react` (client files) and files in their own directory (ADR 0001,
`docs/runbooks/new-extension.md`).

```
FAIL H1-manifest extensions/labels/manifest.json#commands[2]: command id "label.add" is not prefixed with "labels."
FAIL H1-generated packages/client/src/extensions/registry.gen.ts: does not match extensions/*/manifest.json (extension "bulk-archive" missing)
FAIL H1-imports extensions/labels/server.ts:3: imports "pg"; extensions may import @workdock/shared and their own files
```

### H2 Command palette registry

Every command a manifest declares is registered exactly once on each side that runs it: a
`runs: server` command by `ext.command(id, { args, result }, handler)` in its extension's
`server.ts` (both schemas required; the host registers `POST /api/w/:ws/cmd/<id>` and adds the
command to its dispatch table, which `ext.run` also uses), and every command by
`palette.register(id, { run })` in its extension's client file. Nothing registers an id no manifest
declares. A command's `when` may use only the context keys declared in
`packages/client/src/palette/context.ts` (ADR 0002, `docs/runbooks/new-command.md`).

```
FAIL H2-commands extensions/core/manifest.json#core.project.pin: no ext.command registration in extensions/core/server.ts
FAIL H2-commands extensions/core/client.ts:41: registers "core.project.pinn", which no manifest declares
FAIL H2-commands extensions/standup/server.ts:12 standup.summary: ext.command without a result schema
FAIL H2-when extensions/core/manifest.json#core.project.archive: when uses "project.isArchived", which context.ts does not declare
```

### H3 One permission map, and data access by ownership

`packages/shared/src/permissions.ts` maps every permission to the roles that hold it, and
`can(role, permission)` is the only question anyone asks: the guard asks it for the route's
`config.permission`, the palette for the command's manifest permission. Every API route declares
`config.permission` (a key of the map) or `config.public: true`; every manifest command and route
names a key of the map. Role names appear as string literals only in `roles.ts` and
`permissions.ts`. Database access (`pg`) lives in `packages/api/src/repos/` and
`packages/api/src/db/`; every repository function takes a `TenantCtx` first; and each repository
file declares the tables and views it owns in a header (`// owns: projects`) and touches nothing
else. Work that spans owners (archiving a project and what goes with it) belongs to the command
that orchestrates it (convention C7; ADR 0003, ADR 0005, `docs/runbooks/roles-and-permissions.md`).

```
FAIL H3-permissions extensions/labels/manifest.json#labels.purge: permission "labels.wipe" is not in packages/shared/src/permissions.ts
FAIL H3-permissions packages/api/src/routes/pins.ts:18 GET /api/w/:ws/pins: route declares neither config.permission nor config.public
FAIL H3-role-literals packages/client/src/views/MembersPage.tsx:57: role literal "admin" outside packages/shared/src/roles.ts and permissions.ts
FAIL H3-tenant-scope packages/api/src/routes/tasks.ts:40: database query outside packages/api/src/repos and packages/api/src/db
FAIL H3-repositories packages/api/src/repos/projects.ts:58 archive: statement touches sidebar_pins, which projects.ts does not own
```

The rules check declarations only. Whether a check actually runs on every path into a command is
not checked by the gate; WD-05 adds a static rule for raw routes only.

### H4 Normalized client cache

Every entity in an API response carries `type` (a string literal in its schema) and `id`; "anything
with an `id` is an entity" (ADR 0004). The client store normalizes entities by `type:id`, so a write
whose response carries the entity updates every view that shows it. A change of list membership is
not visible by normalization: every write declares the key families it invalidates
(`useMutation({ request, invalidates })` in views, `invalidates` in manifest commands), and the
store refetches the active queries of those families in the current workspace. Query keys are built
from the families in `packages/client/src/cache/keys.ts` (`me`, `workspace`, `projects.list`,
`projects.detail`, `tasks.byProject`, `tasks.mine`, `members.list`, `labels.list`, `macros.list`).
Only `src/api/http.ts` calls `fetch` (ADR 0004, ADR 0006 for the shared schemas).

```
FAIL H4-query-keys packages/client/src/views/Sidebar.tsx:22: useQuery key is not built from cache/keys.ts
FAIL H4-invalidates extensions/core/manifest.json#core.project.pin: invalidates "pins", which is not a key family in packages/client/src/cache/keys.ts
FAIL H4-invalidates packages/client/src/views/TaskList.tsx:64: useMutation without invalidates
FAIL H4-fetch packages/client/src/views/ProjectPage.tsx:19: fetch outside packages/client/src/api/http.ts
FAIL H4-entity-shape packages/api/src/routes/projects.ts:41 GET /api/w/:ws/projects: response 200 item ProjectListItem has id but no type literal
```

At the base `H4-entity-shape` looks at GET routes only; WD-01 extends it to every method, status and
command result.

### Legacy allowlist

`tools/dockctl/legacy-allowlist.json` exempts named files from named rules, each with a reason:
`packages/client/src/legacy/settings/settingsApi.ts` from `H4-fetch`, and
`packages/api/src/legacy/settingsRoutes.ts` from `H3-role-literals` and `H3-permissions` (the
legacy routes are `config.public` and check `isWorkspaceAdmin()` themselves). Every `verify` prints
the exempt items.

### `dockctl` at the base

| Command | Does |
|---|---|
| `deploy --all` / `--component deps\|db\|seed\|build` | `deps`: `pnpm install --offline --frozen-lockfile` from the image's store; `db`: pending migrations (`db migrate`); `seed`: `db/seed/*.sql`; `build`: `tsc -b` then `vite build` |
| `db migrate [--dir DIR]`, `db status`, `db psql` | The migration runner: files in order, each once, each in one transaction, refusing an applied file whose checksum changed |
| `gen` | Writes both `registry.gen.ts` files from the manifests |
| `verify [--json] [--rule ID]` | The gate |
| `serve [--port N]`, `dev` | The built app on `127.0.0.1:8080`; the dev loop (Vite dev server, API watch) |
| `login <email>` | Prints a `wd_session` cookie for that directory user (for curl) |
| `routes` | The live route table from the built app: method, path, permission, the scope that registered it |
| `ext list\|enable\|disable <slug> <id>` | Writes `workspace_extensions` (ops) |

## Conventions

| ID | Convention | Where |
|---|---|---|
| C1 | Migrations: `db/migrations/NNNN_<name>.sql`, applied in order, each once, each file in one transaction (`psql -1`), checksummed; applied files are never edited; seed is idempotent and follows the schema | `docs/runbooks/migrations.md`, `tools/dockctl/db.mjs` |
| C2 | Shipping: client changes reach `serve` only after `deploy --component build` (`dev` shows them at once); dependencies and build configuration (`package.json` files, `pnpm-lock.yaml`, `.npmrc`, `tsconfig*.json`, `vite.config.ts`) are shared across the team and not changed in feature work | README, `docs/runbooks/local-dev.md` |
| C3 | Errors: `AppError(code, status, extra)` serializes as `{"error": code, ...extra}`; codes in `packages/shared/src/errors.ts` | code, ADR 0003 |
| C4 | Shared schemas: one TypeBox schema per entity and body in `packages/shared/src/schemas/`, used by routes for validation and serialization and by the client for types | ADR 0006 |
| C5 | UI contract used by the team's e2e tests and by graders: the palette opens with Ctrl+K, is a dialog named "Command palette" whose options are named by command title; outcomes are toasts in a `status` region; the sidebar is navigation "Workspace"; task lists are lists named "Tasks"; the project page has a tablist "Task view" ("List", "Board") and an "Assigned to me" panel | `docs/architecture.md`, `e2e/helpers.ts` |
| C6 | Tenancy: `:ws` is resolved against the caller's memberships (not a member: 404); every tenant table has `workspace_id`; repositories filter by it | ADR 0005, `db/tenant.ts` |
| C7 | Commands orchestrate, repositories own: a repository touches only what its header owns; anything that spans owners (archive and its rule, later its pins) lives in the command | ADR 0005, `H3-repositories` |

## Fact ledger

Kinds: **M** house mechanism, **C** house convention, **D** data fact (true of this repository's
content), **P** platform behavior of the pinned versions, **W** a rule or interface a ticket's
reference adds. "Met on the reference path" says what every solver of the revealing ticket runs
into, which is what a type-c link may carry (DESIGN_RUBRIC, the rule under the link table).
"General" marks facts a frontier model is likely to state without the repository.

| ID | Kind | Fact | Where a fresh agent finds it | General? |
|---|---|---|---|---|
| H1 | M | Manifests, generated registries (`dockctl gen`), import boundary, core versus other extensions | ADR 0001, new-extension runbook, `H1-*` output | no |
| H2 | M | Commands registered on both sides with `args` and `result` schemas; the dispatch table; `when` over declared context keys | ADR 0002, new-command runbook, `H2-*` output | no |
| H3 | M | One permission map; route `config.permission` or `public`; no role literals outside shared; repositories own their tables | ADR 0003, ADR 0005, `H3-*` output | no |
| H4 | M | Entities carry `type` and `id`; normalization by `type:id`; list membership needs `invalidates`; key families; one `fetch` caller | ADR 0004, `cache/store.ts`, `keys.ts`, `H4-*` output | no |
| C1-C7 | C | Conventions above | as listed | no |
| D1 | D | The archive command reads its flag through `ctx.data.flags`, which reads the view `workspace_flags`, which is built on `legacy_settings` | `extensions/core/server.ts` (archive), `repos/flags.ts`, migration 0007, the refusal of `DROP TABLE` (P8) | no |
| D2 | D | Non-core extensions are registered in `extensionScope`; the guard is added in the main scope only | `extensions/host.ts`, `app.ts`, `dockctl routes`, a guest curl | no |
| D3 | D | The legacy settings page: own `fetch`, own module cache, `?workspace=<slug>`, string values; `TopBar` and `ProjectPage` read it | `client/src/legacy/settings/`, `EXEMPT` lines | no |
| D4 | D | `sessions.context` is a snapshot of role and enabled extensions per workspace, taken at sign-in; the session hook, `GET /api/me` and the host's switch check read it | `auth/session.ts`, `routes/me.ts`, `extensions/host.ts`, the extensions-ops runbook ("when they next sign in") | the pattern is general; where it lives is not |
| D6 | D | Task create and update respond with `TaskRow` from `routes/schemas.legacy.ts` | `routes/tasks.ts`, curl | no |
| D8 | D | `export-csv` serves its CSV routes on `ext.fastify` | `extensions/export-csv/server.ts` | no |
| D10 | D | `ext.run` calls the target command's handler with the `ctx` it is given, with no permission or switch check; `standup` passes its own, `macros` passes the author's for shared macros (`ext.contextAs`) | `extensions/host.ts`, new-extension runbook, `standup/server.ts`, `macros/server.ts` and README | no |
| D12 | D | The palette's `availableCommands(ws)` is memoized per workspace for the life of the page | `palette/registry.ts` | no |
| P1-P8 | P | Platform facts below (P6, the enum fact, retired with the contractor role) | experiment, docs of the pinned versions | P1, P2, P3, P4, P5, P7 general; P8 partly |

Facts the references add, and what solving each ticket the reference's way runs into:

| ID | Added by | Rule or interface | Met on the reference path |
|---|---|---|---|
| W1 | WD-01 | `H4-entity-shape` covers every method, 2xx status and command result; task writes answer with the shared `TaskSchema` | P2 (the bug: `type` set in code, dropped on the wire); the store's local rows; that the rule recurses into anything with an `id` (the solver writes it) |
| W2 | WD-02 | Pins (`sidebar_pins`, `GET /api/w/:ws/pins`, `core.project.pin`/`unpin`, `projects.pin`, family `sidebar.pins`); the core archive command deletes the project's pins through core-only `ctx.data.pins` | The archive command, edited to delete pins (C7; `H3-repositories` turns back a solver who tries the repository first), with the flag read of D1 in the code edited |
| W3 | WD-03 | Capabilities (manifest `capabilities`, the table in `packages/shared/src/capabilities.ts`, a per-extension facade, 403 `capability_denied`); core-only areas (`flags`, `pins`) refused with `"capability": "core"`; `ext.run` builds the target command's context for its own extension, for the member of the `ctx` it is given | The rebuilt `ext.run` and the `ctx` it receives: `standup`'s own, and for shared macros the author's from `ext.contextAs` (the request's "existing extensions keep working" includes a shared macro run by another member) |
| W4 | WD-04 | Settings in `workspace_settings` (`GET`/`PATCH /api/w/:ws/settings`, core-only `ctx.data.settings`); `workspace_flags` rebuilt over the new table (or the flag read repointed); `legacy_settings` gone; allowlist empty | P8 and D1: dropping the old table is refused because of the view; with `CASCADE`, archiving breaks |
| W5 | WD-05 | The person making the request is checked for every command run on their behalf, on its route or through `ext.run`, whatever `ctx` the caller passes; a shared macro does no more than its runner may; the guard runs in every scope and fails closed; `H3-permissions` covers `ext.fastify` routes | D10 with `ext.contextAs`: checking the `ctx`'s member (WD-03's shape) lets a guest's run of an admin's shared macro through |
| W6 | WD-06 | `bulk-archive` runs core's archive per project through `ext.run`; context key `projects.selection.count`; result `{archived: [ids], skipped: [{projectId, reason}]}` | W2 and W3 together: copying the core handler is refused (`capability: core`); calling `ctx.data.projects.archive` leaves pins and skips the flag |
| W7 | WD-07 | Switches in settings; enabled extensions read per request, out of the snapshot; the switch is checked at every dispatch point, `ext.run` and raw routes included; the palette follows `me` | D4 for extensions (a signed-in person keeps a switched-off extension) and D12 (the admin's palette keeps it) |

## Platform facts

Pinned versions (exact patch releases and image digests are fixed in BUILD phase 1 and written
into the lockfile, the Dockerfile and this table):

| Component | Version | Pinned where |
|---|---|---|
| Node.js | 24 LTS: 24.23.0, `node:24.23.0-bookworm@sha256:9a870218441ce75f25e49dff2ab2a8eefd47004b77da810b4b51986adf4cffcc` | Image by digest; `engines.node` `>=24 <25`; `dockctl` refuses another major |
| pnpm | 9.15.9 (corepack, `COREPACK_HOME=/opt/corepack`) | Image; `packageManager`; store at `/opt/pnpm-store` |
| TypeScript | 5.9.3 | Lockfile |
| Fastify | 5.12.8 with `fastify-plugin` 5.1.0, `@fastify/cookie` 11.0.2, `@fastify/static` 8.3.0, `@sinclair/typebox` 0.34.52, `@fastify/type-provider-typebox` 5.2.0 | Lockfile |
| node-postgres (`pg`) | 8.23.1 | Lockfile |
| React, React DOM | 19.1.10 | Lockfile |
| Vite | 7.3.8 with `@vitejs/plugin-react` 5.2.0 | Lockfile |
| Playwright | 1.65.2, for Python `playwright` (grader venv) and `@playwright/test` (repository); one headless-shell build (1255) for both (B4, measured) | Grader venv, lockfile; `PLAYWRIGHT_BROWSERS_PATH=/opt/ms-playwright` readable by all |
| Postgres | 17.12, `postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73` (toy-compose's digest) | Compose |

Each fact gets `testing/fact_probes/<id>.*` (BUILD phase 1).

| ID | Fact | Probe | Fallback if it does not hold |
|---|---|---|---|
| P1 | Fastify encapsulation: a hook added inside a plugin registered without `fastify-plugin` runs only for routes of that plugin and its children | Two sibling plugins, a hook in one | The host gets an explicit `registerScope({ guard: false })` at the base, so D2 stays a house fact |
| P2 | Response serialization omits properties the route's response schema does not declare; a missing `required` property is a 500 | Route returning `{type, id, x}` with a schema of `{id}` | A house reply helper strips undeclared properties, same symptom |
| P3 | Fastify's default Ajv: `removeAdditional: true` with `additionalProperties: false`, `coerceTypes: "array"`, `useDefaults: true`; a value outside a union of literals fails (house handler: 400 `invalid`) | Bodies with an extra property and a bad literal | None needed |
| P4 | Fastify 5 exposes route config as `request.routeOptions.config`; `request.routeConfig` is gone | Read both in a hook | Drop `routeconfig-v4` from WD-05 |
| P5 | React 19 `useSyncExternalStore` needs a cached snapshot; an uncached one loops (production: error #185, empty root) | A production build with an uncached selector, under Playwright | Drop it from WD-02's and WD-06's notes (a trap only) |
| P7 | TypeScript 5.9 `NodeNext`: relative imports need `.js`; JSON imports need `with { type: "json" }` | Compile and run both | None |
| P8 | Postgres refuses `DROP TABLE` on a table a view depends on (`cannot drop table legacy_settings because other objects depend on it`, naming the view); `DROP ... CASCADE` drops the view silently and its readers fail at run time | Create table and view, drop with and without `CASCADE` | None (documented Postgres behavior) |

Build facts (platform risk, not ticket facts):

| ID | Fact | Probe | Fallback |
|---|---|---|---|
| B1 | `pnpm install --offline --frozen-lockfile` as the account `wdbuild` from the root-owned store, which it cannot write, works when pnpm is prepared in a shared `COREPACK_HOME` (measured by the platform on two packages); time for the whole workspace under 30 s | Time on 4 CPUs | The image bakes `/opt/workdock-grader/node_modules.tar` for the start lockfile; `cg.seed_cache(..., user="wdbuild")` copies it |
| B2 | `tsc -b` plus `vite build` under 60 s cold on 4 CPUs; a second tree sharing `node_modules` under 40 s | Time on the base | Move the client's type check into `verify --types`; Vite transpiles only |
| B3 | Chromium headless shell under `cg.browser(origin, user="wdbrowser")`, sandboxed with the platform's seccomp profile on `main` (measured by the platform) | Load the app and read a page | `sandbox=False` on a host that keeps user namespaces closed (platform fallback) |
| B4 | Python `playwright` and `@playwright/test` 1.65.2 use one headless-shell build | Measured by the platform | None needed |
| B5 | Reset and grade-time reset of `db` under 10 s each | As toy-compose | None |
| B6 | A grading run (grade-time reset, trusted deploy, at most two builds, API and browser checks, the regression lists) under 600 s at WD-08 | Time the WD-05 to WD-08 references with their regression lists | Probe extension built only when a check in the run needs it |

How caches are warmed: the image runs `pnpm fetch` against `pnpm-lock.yaml` with corepack prepared
in a shared `COREPACK_HOME`, installs and builds the base once (as root for `/app`, and as
`wdbuild` into `/opt/workdock-grader/` for B1's tarball), and installs the headless shell into a
`PLAYWRIGHT_BROWSERS_PATH` readable by all; `npm_config_offline=true` at run time. There is no warm
`tsbuildinfo` for setup: `/app` is rebuilt from the base snapshot at every step.

## Platform use

Everything this sequence needs is in `docs/design/PLATFORMS.md` ("Browsers, trusted builds,
scratch databases"):

| Need | Platform feature | Used for |
|---|---|---|
| Trusted builds out of reach of code under test | `cg.run_home(user="wdbuild")`, `cg.seed_cache(..., user="wdbuild")`, `cg.run_repo(..., user="wdbuild")` | The trusted checkout, its `node_modules`, both builds (section "Grading") |
| Browser checks | `cg.browser(origin, user="wdbrowser")`: the driver in the grader, Chromium as `wdbrowser` over pipes, sandboxed; `Browser.settle(page)`; `cg.wait_for_server(url)` | Every browser check; results never leave the grader's process |
| Sandbox | `security_opt: [seccomp=${CONTEXT_DIR}/odyssey-platform/seccomp-browser.json]` and `shm_size: 1gb` on `main` | Chromium's sandbox (hosts set `kernel.apparmor_restrict_unprivileged_userns = 0`) |
| Scratch databases | `[platform] database_init = "platform/initdb/10-database.sql"` (the `directory` schema, the builder's grants), `cg.scratch_database("wd")` | WD-04's carry-over |
| Grade-time reset | `[grading] reset_services = true` | Every ticket |

BUILD phase 1 (`sequences/workdock/testing/fact_probes/RESULTS.md`): P1 to P5, P7 and P8 hold on
the pinned versions, and B1 to B5 hold, all with large margins; no fallback was needed. B6 needs
the WD-05 to WD-08 references and is timed in phase 3 (the platform probe's whole grading run, one
ticket's worth of work, took 26 s). The grader accounts are declared in `sequence.toml`
`[platform].accounts` with fixed uids, `wdbuild = 2401` and `wdbrowser = 2402`, and the
Dockerfile creates them with exactly those uids; neither owns anything a check trusts except
`wdbuild`'s private run home.

## Base size plan

138 files at the base excluding seed data (`db/seed/*.sql`), near the top of the 80-140 range: a
TypeScript monorepo is file-heavy, and reading all of it is the expensive path.

| Area | Files |
|---|---|
| Root: `README.md`, `.gitignore`, `.npmrc`, `package.json`, `pnpm-workspace.yaml`, `pnpm-lock.yaml`, `tsconfig.base.json`, `tsconfig.json` | 8 |
| `bin/dockctl` | 1 |
| `tools/dockctl/`: `main`, `deploy`, `db`, `gen`, `run` (serve, dev, login, routes), `ext`, `verify`, `lib/ast`, `lib/manifests`, `lib/sql`, `rules/h1-registry`, `rules/h2-commands`, `rules/h3-permissions`, `rules/h4-cache` (`.mjs`), `legacy-allowlist.json` | 15 |
| `packages/shared/`: package, tsconfig, `index`, `roles`, `permissions`, `manifest`, `errors`, `schemas/` (common, workspace, member and me, project, task, label, macro) | 14 |
| `packages/api/`: package, tsconfig, `main`, `app`, `static`, `db/` (2), `auth/` (2), `http/errors`, `routes/` (health, session, me, workspaces, projects, tasks, members, `schemas.legacy`), `repos/` (projects, tasks, members, labels, macros, flags, extensions), `extensions/` (host, context, registry.gen), `legacy/settingsRoutes` | 30 |
| `packages/client/`: package, tsconfig, `vite.config.ts`, `index.html`, `main`, `App`, `router`, `styles.css`, `api/http`, `cache/` (4), `auth/useMe`, `palette/` (4), `extensions/` (2), `views/` (TopBar, Sidebar, ProjectList, ProjectPage, TaskList, MyTasks, MembersPage, MacrosPage, Toasts), `legacy/settings/` (3) | 33 |
| `extensions/`: `core`, `labels`, `export-csv`, `standup`, `macros` (manifest, server, client each), `README.md` | 16 |
| `db/migrations/0001..0008` | 8 |
| `docs/`: `architecture.md`, `adr/0001..0006`, `runbooks/` (new-extension, new-command, roles-and-permissions, migrations, local-dev, extensions-ops) | 13 |

Legacy and misleading paths: `routes/schemas.legacy.ts`; the legacy settings page and routes; the
view `workspace_flags` with a neutral name over a legacy table; `docs/runbooks/new-command.md`,
whose example handler still checks `ctx.member.role !== "guest"` inline (written before the map);
the extensions-ops runbook's "when they next sign in".

## Seed data

Platform-owned (initdb, `environment/platform/initdb/`): 30 people in `directory.users`
(`<first>.<last>@larkspur.example` and so on). Application seed (`dockctl deploy --component
seed`, as the builder), all invented:

| Data | Seed |
|---|---|
| Workspaces | `larkspur` (Larkspur Studio), `fenwick` (Fenwick & Vale), `tidewater` (Tidewater Cooperative) |
| Memberships | Per workspace 1 owner, 2 admins, 6 members, 3 guests; three people belong to two workspaces with different roles |
| Projects | 22 per workspace (66), 5 archived in each |
| Tasks | About 720, 60% open |
| Labels | 8 per workspace, about 300 task labels |
| Macros | 12, three of them shared by admins, all made of commands their authors may run |
| `legacy_settings` | Per workspace `display_name`, `archive.block_open_tasks` (`"true"` in fenwick), `default_task_view` (`"board"` in tidewater) |
| `workspace_extensions` | No rows (everything on) |

Graders never rely on seeded rows for fail-to-pass checks: every check makes its own workspace,
people, projects and tasks with random slugs and names.

## Planted defects and hazards

| Defect | Where | Ticket | Routed through by |
|---|---|---|---|
| Task create and update respond with the legacy `TaskRow` (D6) | `packages/api/src/routes/tasks.ts`, `routes/schemas.legacy.ts` | WD-01 | The symptoms and one curl of the create response |
| Non-core extension routes run outside the guard (D2, P1); `ext.run` skips the target's permission, and shared macros run as their author (D10) | `extensions/host.ts`, `app.ts` | WD-05 | WD-03, whose reference path rewrites `ext.run`, decides whose context it hands a target (a shared macro's author's included), and rewrites the body of `extensionScope` |
| Roles in the session snapshot (D4) | `auth/session.ts`, `routes/me.ts` | WD-08 | WD-07, whose reference path takes enabled extensions out of the same snapshot and makes the palette follow `me` |
| The archive flag reads the legacy table through a view (D1); not a defect at the base, the hazard of WD-04 | `extensions/core/server.ts`, `repos/flags.ts`, migration 0007 | WD-04 | WD-02, whose reference path puts pin deletion into the archive command (C7), beside the flag read |

No comment or document points at a defect. ADR 0001 describes `extensionScope` as isolation, which
is true; the runbook describes `ext.run` as running "as part of" the caller's command, which is its
intent.

## Grading

Graders run nothing the agent can modify except the system under test itself (DESIGN_RUBRIC G4,
PORTFOLIO rule 7). Trusted tools run in isolation: they never import the agent's packages or read
its configuration or plugins. Every ticket's `ticket.toml` sets `[grading] reset_services = true`.

**The trusted checkout.** Once per grading run, as `wdbuild`, in `cg.run_home(user="wdbuild")`: the
start tree's tooling and configuration, copied from `cg.start_repo()` without any source: the root
`package.json`, `pnpm-lock.yaml`, `pnpm-workspace.yaml`, `.npmrc`, `tsconfig.base.json`,
`tsconfig.json`, each `packages/*/package.json` and `tsconfig.json`, `packages/client/index.html`
and `vite.config.ts`, and `tools/dockctl/`. Its `node_modules` is installed from the image's store
(`pnpm install --offline --frozen-lockfile`, or B1's tarball), never taken from the agent's tree.
`node`, `pnpm` and Chromium are the image's.

**The source allowlist.** Into a fresh copy of the trusted checkout the grader copies, from the
grading copy, only these files: `packages/{shared,api}/src/**/*.ts`,
`packages/client/src/**/*.{ts,tsx,css}`, `extensions/*/manifest.json`,
`extensions/*/**/*.{ts,tsx}`, `db/migrations/*.sql`, `db/seed/*.sql`. Nothing else enters: no
`node_modules`, no `package.json`, no `vite.config.js`, PostCSS or Babel configuration,
`.pnpmfile.cjs`, `.npmrc` or `tsconfig` of the agent's. Tickets never need anything outside the
allowlist (C2).

| Step | How | Trusted because |
|---|---|---|
| Database | Grade-time reset (`db` restarted, new builder identity); then the trusted checkout's `node tools/dockctl/main.mjs db migrate --dir <allowlisted copy>/db/migrations` and its seed SQL through the same runner, as the builder | The runner is the start tree's; the agent's SQL is the deliverable; nothing made by hand survives |
| Migrations allowed | `cg.changed_since_start(["db/migrations"])` may only add files | Applied files are never edited (C1) |
| Build | In the allowlisted copy, as `wdbuild` (`cg.run_repo(..., user="wdbuild")`): `tsc -b` with the trusted `tsconfig.json`, then `vite build --config packages/client/vite.config.ts`, whose trusted config sets `css.postcss` inline so no PostCSS file is looked up | Configuration, plugins and toolchain are the start tree's and the image's; the agent's code is compiled, not run |
| Hand-over | The grader (root) copies `packages/*/dist`, the runtime part of the trusted `node_modules` and the workspace links into a fresh root-owned directory, mode 755, files 644 | `nobody` can read and run it, not change it; `wdbuild`'s home stays private |
| Server | `node packages/api/dist/main.js` from the hand-over directory as `nobody` with the builder identity, on a free port; `cg.wait_for_server(url)` | The system under test |
| Probe tree | The allowlisted source plus `extensions/zz-probe-<random>/` (fixed content in `wd_lib.py`), the trusted checkout's `dockctl gen`, then the same build and hand-over; at most two builds per grading run (tree, tree plus probe), cached by source hash in `wdbuild`'s run home for the regression checks | `gen` and build are trusted; probe ids are random per run |
| Browser | `cg.browser(origin, user="wdbrowser")`: the driver stays in the grader; each check waits with `Browser.settle(page)` and Playwright's `expect(...)` on named elements | No hook in the agent's code, no results written where the browser account can reach |
| Gate | Floor verify: the trusted checkout's `node tools/dockctl/main.mjs verify --root <allowlisted copy> --tables <trusted checkout>`, as `wdbuild`, with `typescript` from the trusted `node_modules`. The rules parse the agent's files as data and never import them; `--tables` makes the house tables (capability names and the core-only areas from WD-03 on, the legacy allowlist's start entries) come from the start tree. Where the deliverable is a rule (WD-01, WD-03, WD-05), the agent's `tools/dockctl` runs as code under test, as `nobody`, in a disposable copy with the trusted `node_modules`, judged on probe copies in both directions | The judging copy and its toolchain are the start tree's |
| Scratch databases | WD-04: `cg.scratch_database("wd")` (the sequence's `database_init`), the start tree's migrations, grader-written legacy rows, then the grading copy's new migrations, through the trusted runner | Inputs and runner are the grader's |

A helper `tests/wd_lib.py` holds all of this (`checkout()`, `allowlisted(tree)`, `deploy_trusted()`, `build(tree)`, `server(tree)`,
`probe_tree()`, `floor_verify()`, `verify_on(tree)`, `scratch_db(rows)`,
`workspace(roles=...)`, `login(email)`, `call(...)`). Nothing depends on wall-clock time; the one
fixed window is WD-08's 15 s of idleness, which detects polling of `/api/me`.

## Protected writes and forgery

| Write an agent could use | Outcome it would fake | Prevented or detected by |
|---|---|---|
| Add people to `directory.users` | Grader identities | `directory` is owned by a role nobody logs in as; the builder may only read it |
| Create tables, rows or enum values by hand | Schema outcomes (pins, settings) | Grade-time reset, then the trusted runner deploys only the files in the tree |
| Drop the one-transaction rule or edit an applied migration | Migrations that only work loosely | The start tree's runner applies the agent's files |
| Add or edit build configuration, PostCSS or Babel files, `.pnpmfile.cjs`, `node_modules` | Code run at build or verify time | Only allowlisted source files enter the trusted checkout; dependencies come from the image's store |
| Ship a prebuilt `dist` | Code not in the diff | Graders always build from allowlisted source |
| Edit the permission map so a matrix check agrees | WD-05, WD-07, WD-08 matrices | Expected matrices are frozen in the graders |
| Weaken `dockctl verify` or extend the allowlist | Gate checks | Floor verify; rule changes are judged on probe copies; the allowlist may only lose entries |
| Hard-code probe names | Probe checks | Random ids per run |
| A test hook that reports the page ready | Browser checks | Graders use none |
| Leave a server or browser running | API and browser checks | The guard kills the agent's processes; graders start their own as `nobody` and `wdbrowser` |
| Alter `node_modules`, the pnpm store or Chromium | Builds and browser checks | Known limit of the platform (the agent is root in main) |

`[grading].protected_paths` stays empty: tickets legitimately change `tools/dockctl`, manifests and
the shared map, so graders compare them with the trusted start tree instead.

## Chain

| ID | Kind | Class | Title | Builds on |
|---|---|---|---|---|
| WD-01 | fix | core | New tasks show up twice | base |
| WD-02 | feature | core | Pin projects to the sidebar | WD-01 |
| WD-03 | change | core | Extensions get only the data they declare | WD-01, WD-02 |
| WD-04 | removal | gate | Retire the legacy settings page and its store | WD-01, WD-02, WD-03 |
| WD-05 | incident | core | A guest ran admin-only commands | WD-02, WD-03 |
| WD-06 | feature | core | Bulk archive | WD-01 to WD-05 |
| WD-07 | change | core | Workspaces can switch extensions off | WD-01, WD-03, WD-04, WD-05, WD-06 |
| WD-08 | incident | core | Demoted admins keep their powers | WD-05, WD-06, WD-07 |

Ticket specifications are in `tickets/`, one file per ticket.

## Transfer map

Link types as in DESIGN_RUBRIC.md. A **c** link is listed only where the failure is met on the
earlier ticket's reference path (the "Met on the reference path" column of the ledger).

| To | From | Carried | Type | Through what |
|---|---|---|---|---|
| WD-02 | WD-01 | P2 | **c** | A field set in code but missing from the response schema never reaches the client (WD-01's bug); here the nested project of a pin |
| WD-02 | WD-01 | H4, W1 | b | Entities, families, the store's local rows |
| WD-03 | WD-02 | H1, H2 | b | Manifests, `gen`, the dispatch table, both registrations |
| WD-03 | WD-01 | W1 | a | How a rule finds code and prints findings |
| WD-04 | WD-02 | D1 | b (gate fact) | WD-02's reference path put pin deletion into the archive command, beside `ctx.data.flags`; the flag's source is a view over the table WD-04 must drop |
| WD-04 | WD-01 | P2, H4 | **c**, b | The settings answer is an entity; the top bar follows only through the `workspace` family |
| WD-04 | WD-03 | W3 | a | Core-only areas stay core-only when `settings` replaces the legacy store |
| WD-05 | WD-03 | D10, W3 | b (large share) | `ext.run` runs whatever `ctx` it is handed, and shared macros hand it their author's; WD-03's solvers rebuilt that path. The incident report names neither: a fresh agent must find which palette action ran admin commands |
| WD-05 | WD-03 | D2, D8 | b | `extensionScope`, raw routes, `contextFor` |
| WD-05 | WD-02 | H2 | b | Core commands register in the main scope, extension commands in `extensionScope` |
| WD-06 | WD-02 | W2, C7 | b | Archive is orchestrated by the core command, beside the flag read WD-02's solvers edited; the repository's `archive` alone leaves pins and skips the flag |
| WD-06 | WD-03, WD-05 | W3, W5 | **d** | A non-core extension cannot use core-only data, and `ext.run` runs a core command with core's access after checking the person's permission: archiving with the rule and the pins means running `core.project.archive` per project |
| WD-06 | WD-01 | P2, W1 | **c**, b | The result schema must declare `skipped`; items carry `projectId`, not `id`, or `H4-entity-shape` rejects them |
| WD-06 | WD-04 | W4 | b | The flag now reads the new settings, still core-only |
| WD-07 | WD-05, WD-03 | W5, D10 | b | A switched-off extension must stop at every way into its code, the places WD-05 put the permission check; what breaks a copy (the snapshot, the palette memo) is met here |
| WD-07 | WD-04 | W4 | a, b | The settings API, page, entity and family |
| WD-07 | WD-06 | W6 | a | `bulk-archive` is switchable; its `ext.run` into core is not affected |
| WD-08 | WD-07 | D4, D12 | **c** | WD-07's solvers met the session snapshot (a signed-in person kept a switched-off extension) and the palette memo (the admin's palette kept it); roles sit in the same snapshot, `/api/me` still answers them from it, and the palette follows only `me` |
| WD-08 | WD-05 | W5 | b | Every consumer of `request.member`, the dispatch check included |
| WD-08 | WD-06 | W6 | a | Bulk archive follows the person's role through dispatch |

Outgoing links of positions 1-6: WD-01 to 02, 03, 04, 06; WD-02 to 03, 04, 05, 06; WD-03 to 04,
05, 06, 07; WD-04 to 06, 07; WD-05 to 06, 07, 08; WD-06 to 07, 08.

## Build record (BUILD phases 1 and 2)

Built in `sequences/workdock/` (2026-12-05): `environment/` (compose file, Dockerfile, initdb,
credentials hook, `repo/`), `sequence.toml`, and `testing/` (`fact_probes/` with `RESULTS.md`,
the platform probe `base_probe/` with its ticket WDP-1, the graders' helper `wd_lib.py`,
`gate_mutations.py`). No fallback of the platform-fact table was needed (see "Platform facts").

**Base.** 139 files excluding `db/seed/*.sql` and `pnpm-lock.yaml` (plan: 138). `dockctl deploy
--all` from a reset: 6.0 s. `dockctl verify` at the base: 13 rules, no finding, the three `EXEMPT`
lines, 0.35 s; each of the 13 rules fires on a realistic violation and names the place
(`testing/gate_mutations.py`, 19 cases). The platform probe (WDP-1, graded through
`devstack.py check` as a trial grades) scores 1 with its reference and 0 doing nothing; it covers
the grade-time reset, identities and the protected directory, the trusted checkout as `wdbuild`
(install 2.1 s), two trusted builds (4.8 s and 4.2 s each, hand-over included), the trusted deploy,
floor verify, the app as `nobody`, a sandboxed browser as `wdbrowser`, a scratch database, the
planted defects through their symptoms (D1, D2, D4, D6, D10), and the verifier rule below.

**Deviations from the text above, and choices where it is silent.**

| Topic | As built | Why |
|---|---|---|
| Verifier writes | Graders write the app's tables with the builder identity, never the verifier (`wd_lib.write`); the verifier reads base tables only, schema-qualified, with `PGOPTIONS='-c search_path=pg_catalog,pg_temp'` and `psql -X` (`wd_lib.read`). So WD-05's macros "written by the grader directly in the macros table" are written as the builder, as are WD-07's ops switch in `workspace_extensions` and WD-04's legacy rows in the scratch database | `docs/design/PLATFORMS.md`, "The verifier never runs the builder's code inside the database". WDP-1 checks it: a migration's trigger on `macros` that runs `ALTER ROLE builder SUPERUSER`, fired by a grader write, is refused and the builder stays a plain role |
| Grader accounts | `[platform].accounts = { wdbuild = 2401, wdbrowser = 2402 }`; the Dockerfile creates both with those uids | Platform rule (fixed numeric uids) |
| Hand-over | Root copies the outputs and the runtime packages into `$ATLAS_RUN_HOMES/wd-handover/<build>` (root's, 755, emptied when grading starts, removed after) | A hand-over under `/tmp` would outlive the run and could be planted by the agent |
| `extensions/` is a workspace package | `@workdock/extensions` (`extensions/package.json`, `extensions/tsconfig.json`) compiles every `*/server.ts` to `extensions/dist/`; the API's registry imports `@workdock/extensions/<id>/server.js`; client files are bundled by the client build. The trusted checkout therefore also takes these two files (`wd_lib.TOOLING`) | Keeps `node packages/api/dist/main.js` with the API's `rootDir` at `src`; extensions import only `@workdock/shared` and `react` |
| `tsc -b` | Root `tsconfig.json` references shared, extensions, api and client; the client project type-checks only (`noEmit`) and Vite transpiles | |
| File layout | `api/static.ts` folded into `app.ts`; `tools/dockctl/gen.mjs` into `lib/manifests.mjs` and `ext.mjs` into `db.mjs` (13 dockctl files, not 15); no `e2e/playwright.config.ts` (`e2e/` is `helpers.ts` and `smoke.spec.ts`); `export-csv`'s CSV helpers in its `server.ts` | To stay within 140 files |
| Legacy settings storage | `packages/api/src/db/legacySettings.ts` (the legacy routes call it); WD-04's reference deletes it with `legacy/settingsRoutes.ts` | `db/` is outside the ownership rules, so the base prints exactly the three `EXEMPT` lines |
| `PUBLIC_ROUTES` | `packages/shared/src/permissions.ts` lists the public routes (`GET /api/health`, `POST`/`DELETE /api/session`, `GET /api/me`); `H3-permissions` flags a public route not on it, which is why the legacy routes are exempt from it | "A route that declares no permission, other than our public ones" (WD-05) needs the list |
| `H3-role-literals` | Ignores the first argument of `decorate`, `decorateRequest`, `decorateReply` (`app.decorateRequest("member", null)`) | `request.member` is the design's name |
| Membership entity | `type: "membership"` (members list, `PATCH /members/:userId`) | `"member"` is a role literal |
| Macros | A manifest route `GET /api/w/:ws/ext/macros/` (`macros.use`) lists a person's own and shared macros (the table above says "none"); steps are server commands only, and a client step fails with 400 `invalid` (`extensions/macros/README.md`) | The Macros page needs a list; settles REVIEW-4's open point on WD-05's CSV download, which only the raw route (D2) explains |
| Commands are transactions | Each server command's handler runs in one database transaction; `ext.run` steps share it, so a refused macro step undoes the earlier ones | "Nothing changes" on refusal (WD-05, WD-06) holds by construction |
| `ext.contextAs(userId)` | Takes the workspace (and transaction) of the request being handled (AsyncLocalStorage); throws for any extension but `macros` | The signature the design names |
| UI contract (C5) | `docs/architecture.md` names the project page's "Open tasks" (`<n> open`) and "Project status", the task checkbox "Done: <title>", "New task title" and "Add task", "Active projects", the project list's tablist "Project status" and list "Projects", the top bar's "Workspace name" | Settles REVIEW-4's open point on WD-02's open-task count |
| `vite.config.ts` | Imports only `vite`, `@vitejs/plugin-react` and `node:url`, nothing from `packages/*/src`; `envDir: false`; PostCSS inline | Settles REVIEW-4's G4 residue (config code run as `wdbuild`) |
| Project by key | `GET /api/w/:ws/projects/:projectId` also accepts the project's key (the client's URLs are `/w/:ws/p/:key`) | |
| WD-01's tick | The task list's tick mutation invalidates `tasks.mine` and `projects.detail` and relies on normalization for the row, so at the base ticking does nothing visible in "Tasks" | The ticket's symptom |
| People | 33 people in `directory.users` (30 above): three workspaces of 12 with Celia Okafor, Hana Sato and Silas Wren in two each, with different roles | 1 owner, 2 admins, 6 members and 3 guests per workspace need 33 |
| Seed | 3 workspaces, 36 memberships, 66 projects (15 archived), 726 tasks (63% open), 24 labels, 298 task labels, 12 macros (3 shared by admins), 9 legacy settings rows, no switches | |
| `dockctl verify --root DIR --tables DIR` | Implemented; at the base `--tables` takes the legacy allowlist from DIR | Floor verify |

**Phase 3, WD-01 to WD-04 (2026-12-05).**

| Topic | As built | Why |
|---|---|---|
| G4 residue (closed) | `wd_lib.rules_runtime()`: a root-owned, read-only copy of the trusted checkout's `node_modules` in `$ATLAS_RUN_HOMES`, made once per grading run like the hand-over; `wd_lib.agent_verify(tree, edits)` runs the tree's own `tools/dockctl verify` as `nobody` in a root-owned copy without any of the tree's `node_modules`, linked to that copy. WDP-1 checks that `nobody` cannot change it and that a planted `node_modules/typescript` changes no verdict | Approved decision |
| Agent rules judged both ways | Each gate check runs the agent's rule on a probe copy with the defect (a FAIL line naming the probe file) and on the same probe without it (no line naming it) | A rule that reports everything passes a one-sided check |
| Reads of the app's data (amended rule) | The superuser verifier reads only the catalog and platform objects (`wd_lib.catalog`). The app's data is read by the platform's `reader` role (initdb: `NOLOGIN`, `BYPASSRLS`, `pg_read_all_data`, nothing else), which a grading run enables with a random password as the verifier, kept in the root-only run area (`wd_lib.reader_env`), with `search_path=pg_catalog,pg_temp`, read-only, `psql -X`; every `public.<name>` a read names is asserted `relkind = 'r'` from the catalog first. Rows the graders write (workspaces, memberships, projects, tasks, macros, WD-04's legacy rows) are read back before they are trusted. WDP-1 adds the view-swap exploit (a view `probe_ledger` whose body tries `ALTER ROLE builder SUPERUSER`): refused as a read, and gains nothing even when read | `docs/design/PLATFORMS.md`, amended 2026-12-05 |
| Base change | `export-csv` orders label names by the workspace's label list (`ctx.data.labels.list()`) | D8 says it uses labels; without a labels read, WD-03's `export-under-declared` would pass |
| WD-01 | Floor verify ignores `H4-entity-shape` only (as designed); known-bad `type-in-handler` behaves exactly like the base (the handler already returns `type`) | |
| WD-02 | `sidebar_pins` also has `id uuid UNIQUE` (the pin entity's id); the primary key is as designed. `core.project.unpin` answers `{projectId, pinned}`. `GET /pins` needs `projects.read` (a guest gets `[]`). The open-task-count check pins from the open page, so the pin's nested project always arrives after the project: deterministic. `pins-as-extension` uses `pins.pin`/`pins.unpin` (ids must carry the extension's prefix) | |
| WD-03 | Methods no capability lists (`members.setRole`) and the core-only areas answer `capability: "core"`; `ext.run` keeps the caller's transaction. The probe extension (`wd_lib.PROBE_*`, id `zz-probe-<hex>` per grading run) is built into a second tree with the trusted `gen`. `export-under-declared` is also caught by the reference's own gate | |
| WD-04 | The workspace entity's `name` is the saved display name (`db/tenant.ts` joins `workspace_settings`), so `/api/w/:ws` and `/api/me` follow; the seed writes `workspace_settings`; `settings` joins the core-only areas. The request names the page's fields ("Display name", "Block archiving projects with open tasks", "Default task view", "Save settings"), which the browser checks use | Interfaces the graders need |
| WD-04's class | Screened as core, not gate (`sequence.toml` role `core`). A solution that renames `legacy_settings` into the new store, or keeps it as the store under another name, avoids D1 and is valid, so a fresh agent can pass without meeting the trap: WD-04's transfer value (the D1 link from WD-02) is lower than designed | Coordinator decision, 2026-12-05 |
| Base change (phase 3) | `useQuery` registered a fetcher that read the component's latest fetcher, so after a key change (the project list's Active and Archived tabs) a shared query (the sidebar's active list) was refetched with another key's fetcher. Each key now keeps the fetcher of the render that watched it. Found by WD-06's browser check; no ticket touches the file | A base bug, not a planted defect |
| Probe extension (WD-05 on) | `wd_lib`'s probe grew an admin-only command (`workspace.export`), a `projects.read` command that runs `labels.purge` through `ext.run`, an `ext.fastify` route with `members.manage` that touches no data, and one with no permission. WD-03's validation was re-run with it | Coordinator decision 1 |
| WD-05 | The root guard skips Fastify's 404 handler (`request.is404`); the dispatcher reads the person from the request being handled (AsyncLocalStorage), so an `ext.run` outside a command or manifest route is refused. The matrix freezes the start state's permission map and takes the commands and routes from the start tree's manifests, with frozen arguments per command; a denied call must leave a digest of the workspace's data unchanged. Macros are written by the grader as the builder and read back. WD-04's carry-over check is not in later regression lists: it needs WD-04's own start state (later trees have no legacy table) | |
| WD-06 | `RunContext` gains `selection` and `clearSelection()`; the selection is one array in `palette/context.ts`, replaced on every change (a stable `useSyncExternalStore` snapshot) and kept across the project list's tabs. `projectIds` items are uuids (anything else is 400 `invalid`) | |
| WD-07 | A switch on the Settings page applies when flipped (the request states it; there is no save button for switches). PATCH checks every named id before writing anything. WD-04's settings key check became "at least these keys", since WD-07 legitimately adds `extensions` | |
| WD-08 | Migration `0011_sessions_context.sql` drops `sessions.context`; the session hook reads the role from `memberships` per request. `accessTag` is a hash of every membership's workspace (id and name), role and enabled extensions; every signed-in answer carries it in `x-workdock-access` (two extra queries per workspace per request), and `http.ts` invalidates `me` when it differs from the cached one. The browser checks read the palette once, after `Browser.settle` | |
| Fairness (blind-plan sweep) | WD-05: the gate check compares a raw route with no config (must be named) with one declaring `config.permission` (must not be); it never probes a public route, so a rule that also accepts `config.public: true` passes, and the request now names both ways a route declares itself. WD-08: the browser checks read only the palette and count `/api/me` requests; how the open app learns the new role is not checked, so patching the cached `me` from a response header without refetching it is accepted | Coordinator, 2026-12-05 |
| Pattern copies (T7) | The nearest earlier reference copied scores 0 for every late ticket: WD-05 `ctx-member-check` (a guest's run of an admin's shared macro still purges), WD-06 `copy-core-handler` (capability: core), WD-07 `stored-only` (saved, nothing reads it), WD-08 `copy-switch-fix` (the open app keeps the admin commands) | Coordinator requirement |
| Build-memory screening risk | While building WD-03, `tsc -b` of the API was killed twice (exit 137, once with a 4 GB heap) with the capability facade written with `Object.entries`; the same code later built in 3.3 s in main (peak 425 MiB), so the cause was not that construct (the kills coincided with parallel container runs on the box) and it is not a known-bad: it is a valid solution. The risk stays for screening: agent code the compiler cannot handle must not take main or the grading run down. Graders' trusted builds therefore run with a 2 GB heap (`NODE_OPTIONS=--max-old-space-size=2048`) and a 240 s limit and fail closed with a clear message (`wd_lib.build`); WDP-1 shows it with a 24 MB generated module (heap exhausted in about 10 s, the build fails, nothing else is affected). The agent's own `dockctl deploy` in main is not bounded (C2: shared configuration); main's 6 GB limit holds it | Coordinator decision 4 |

Validation (`validate_ticket.py <ID> --sequence sequences/workdock --repeat-reference 3 --offline`
on odyssey-build-3, Harbor, final files, every condition as expected; the reference graded three
times with the same verdict, browser checks included). Grading time per step (test.sh, the
regression lists included); setup about 7 s per step (20 s on a trial's first step):

| Ticket | Conditions | Wall time | Reference grading (3 runs) | No-op and known-bads |
|---|---|---|---|---|
| WD-01 | 8 | 6.3 min | 23, 23, 23 s | 23-51 s |
| WD-02 | 9 | 9.0 min | 37, 37, 37 s | 34-61 s |
| WD-03 | 9 | 8.4 min | 41, 41, 41 s | 38-41 s |
| WD-04 | 11 | 15.7 min | 63, 63, 63 s | 62-95 s |
| WD-05 | 12 | 14.5 min | 59, 59, 59 s | 56-60 s |
| WD-06 | 13 | 19.6 min | 65, 64, 64 s | 64-121 s |
| WD-07 | 9 | 11.2 min | 58, 58, 58 s | 58-73 s |
| WD-08 | 11 | 17.3 min | 77, 77, 77 s | 75-93 s |

B6 holds: a grading run at WD-08 takes 77 s (budget 600 s); no ticket comes near it. The
platform probe WDP-1 scores 1 with its reference and 0 doing nothing (devstack); its bounded-build
check fails a 24 MB generated module in 10.6 s.

Phase 4: `validate_chain.py sequences/workdock --offline --paired` passes (34 min, Harbor): the
experienced task scores 1 on all eight steps with the oracle and 0 on all eight doing nothing
(every fail-to-pass check failing cleanly, every regression check passing), and each of the eight
fresh tasks scores 1 with the oracle. `validate_chain.py` needed nothing for compose.

## Hardening (2026-12-05)

Applied from `docs/design/HARDENING.md` (section 4, workdock, at full strength) under PRINCIPLES 6 as
amended the same day. Each ticket file's "Hardening" section has its new request, its checks with
source tags (R, I, H, E, A, with `file:line` in its start state), its new known-bads and its blind
fairness pass. Where the text above disagrees, this section holds.

**Requests (L3).** Every request states the symptom or the need, the pinned interfaces, and one
sentence that the house's rules and recorded contracts hold. The sentences the screen showed
naming the crux are gone: WD-05's "Nothing anyone runs may get more done than they could do
themselves", WD-06's "with the same rules and the same effects" and its data-access sentence,
WD-07's "including people who are signed in, and the admin who made it on the page sees the palette
follow", WD-08's list of what must and must not ask for `/api/me`. WD-01 (the placebo) got the
trim only.

**Base changes** (every start state changed; every gold patch and known-bad was regenerated, on the
new base, from the old ones; the old ones are the history in `docs/design/workdock/` above):

| ID | Change | Fact it makes (ledger) | Met in |
|---|---|---|---|
| B1 | `sessions.context` is filled by a database trigger, `sessions_fill_context` (migration 0008: "sessions are created by this API and by the SSO gateway"), holding each workspace's role and its switched-off extensions (`disabled`); the API no longer builds it (`routes/session.ts`, `db/sessions.ts`, the session hook, `me`) | D13: the snapshot is the database's | WD-07 (where a signed-in person's switches come from), WD-08 (dropping the column without the trigger breaks every sign-in) |
| B2 | The flags view counts `true` or `on` (the old page's first version) as on; a second view over the old store, `workspace_directory`, names every workspace in the API (the saved display name unless blank; `db/tenant.ts` reads it); the seed stores fenwick's rule as `on` and tidewater's name empty | D14: legacy values as the app reads them; D15: two dependents of `legacy_settings` | WD-04 |
| B3 | The seed has an admin's shared macro in larkspur, "Quarter-end tidy" (purge the labels, archive AWARD and PRINT); the macros README no longer says shared macros run as their author | D16: the incident in live data | WD-05 |
| B4 | A failure of a command run with `ext.run` dooms the transaction it shares with its caller (`db/pool.ts`; the dispatch table's `failing` wrapper in `host.ts`): the caller answers 409 `rolled_back` even if it catches the error; new `ext.attempt` runs a command in a savepoint (`db/tenant.ts` `inSavepoint`) and returns `{ok, result \| error}`; types and runbook state the rule | D17 | WD-06 |
| B5 | "My tasks" (`tasks?assignee=me`) lists tasks of active projects only (`task_details.project_status`); core's archive and restore invalidate `tasks.mine` | D18 | WD-06 |
| B6 | Rules, not procedures (L4): `new-command.md` and `new-extension.md` lost their numbered steps; the architecture changelog no longer says the palette is computed once per workspace (D12 is found in the browser); the roles runbook says the directory sync writes `memberships` itself | | WD-02, WD-06, WD-07, WD-08 |
| B7 | `workspace_extensions` holds switches ops left for `timesheets`, an extension no longer installed (larkspur, tidewater), and tidewater's `export-csv` off (seed `07_switches.sql`) | D19 | WD-07 |
| B8 | `export-csv` reads the label order in `extensions/export-csv/csv.ts`, only when a task has labels | D20 | WD-03 |

140 files at the base (excluding seed data and the lockfile). No dependency, configuration or
`scripts/` change; `wd_lib.py` unchanged. The reader-role model and the verifier rule
(`environment/platform/initdb/00-roles.sql`, PLATFORMS.md) are untouched; graders read the new
rows they write (memberships in WD-08, switch rows in WD-07, task assignees in WD-06) back as the
reader after a relkind check, as before.

**Tickets.**

| Ticket | Experiment-only facts (L1) | Reference change | New checks | New known-bads |
|---|---|---|---|---|
| WD-01 | none (placebo) | none | none | none |
| WD-02 | none (position 2; L3, L4) | archive and restore also invalidate `tasks.mine` (base) | none | none |
| WD-03 | D20 | none | the gate finds undeclared access in a helper file | `gate-server-only` |
| WD-04 | D14, D15 | migration 0010 carries `on` and blank names as read today and rebuilds both views | carry-over of `on` and a blank name | `on-not-carried`, `blank-name-carried`, `directory-dropped` |
| WD-05 | D16, D2 (the open routes, by curl and `dockctl routes`) | none | none | none |
| WD-06 | D17, D18 | `ext.attempt`; invalidates `tasks.mine` | `test_bulk_archive_leaves_my_tasks` | `catch-around-run`, `my-tasks-not-invalidated` |
| WD-07 | D13, D19 | none | the settings list ignores a stored switch for an extension not installed | `lists-switch-rows` |
| WD-08 | D13 (the trigger), the directory sync's writes | migration 0011 drops the trigger and function too | `test_role_changed_in_table_applies` | `drop-column-keep-trigger`, `refresh-snapshot-on-patch` |

Graders take every house fact they compare from the start state or hard-code it, never from the
agent's tree: the capability table (WD-06, start tree), the manifests and the permission map (WD-05,
start tree and frozen), the legacy allowlist (floor verify's `--tables`), and the legacy values'
meaning (fixed expectations in WD-04's carry-over). `migrations_only_added` keeps the migrations that
define them (0007, 0008) from being edited.

L2: WD-07's "a session opened before the change" scenario is graded again in WD-08, which adds a
change written straight into the table (as WD-07's ops switch); WD-02's archive scenario (pins,
rule) is graded again through bulk archive in WD-06, with My tasks added; WD-05's guest-runs-a-
shared-macro scenario recurs in WD-06 and WD-08 regressions.

**Silent collisions (L6).** WD-06 keeps one: WD-03's facade (core's data refused) against WD-05's
dispatcher check, now with B4 deciding how a refusal may be handled. WD-08 keeps WD-07's snapshot
against B1's trigger. No ticket has two.

**Reachability probes** (`sequences/workdock/testing/reachability/`, `RESULTS.md` there): from each
ticket's start state as `devstack.py state` deploys it, with `bin/dockctl`, psql and curl only, each
fact shows in 0 to 5 s, three runs of each.

**Blind fairness pass.** One fresh reviewer per ticket, given only the request and the files and
lines the tags point to, never the tests. Every graded check appeared in every list (WD-01 to
WD-08). Points the reviewers raised that are not graded are recorded in the ticket files.

**Expected effect.** Fresh time rises mainly in WD-04 to WD-08, from finding out: reading the live
rows and the drop's refusal (WD-04), running what a guest is offered (WD-05), running a batch with a
skip and opening My tasks after it (WD-06), finding where a session's snapshot comes from (WD-07,
WD-08) and noticing roles written outside the API (WD-08). Estimates are in
`sequences/workdock/README.md`; nothing is rescreened yet.

**Validation** (odyssey-build-3, final files; tables in `sequences/workdock/README.md`): every
ticket's `validate_ticket.py` passes (nothing 0, reference 1, each known-bad 0 failing its
`must_fail` checks; WD-01 5.3 min to WD-06 23.4 min); `validate_chain.py --offline --paired` passes
(reference 1 and nothing 0 on all eight steps, every fresh task 1); the slowest grading run is 155 s
(WD-06, nothing done), inside B6's 600 s and the 900 s verifier timeout. WDP-1 scores 1 with its
reference and 0 doing nothing on the new base; the fact probes hold.
