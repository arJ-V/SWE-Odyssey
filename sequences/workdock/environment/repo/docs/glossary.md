# Glossary

The words we use in code, docs and reviews, with where each lives. When two words compete, the one
here wins: write "workspace", not "team" or "org"; "member", not "user", for a person in a workspace.

| Term | Meaning | Where |
|---|---|---|
| **access log** | One row per request made with an API token, and per request to a command or an extension route however it was authenticated: who, how (`auth`), the route, the status, the `User-Agent`. Written after the answer, refused requests included. Says *who asked*; the activity log says *what changed* | `access_log` (`0012_api_tokens.sql`), `packages/api/src/tokens/auth.ts`, ADR 0009 |
| **action** | An activity event's name for what was done: a command id (`core.project.archive`) or a route's action (`tasks.update`) | ADR 0007 |
| **activity event**, **activity log** | One change people can see in a workspace, with the actor, the entity and its values before and after; recorded in the change's transaction. The log is the workspace's history and the API's change feed | `activity_events` (`0010_activity.sql`), `packages/api/src/repos/activity.ts`, ADR 0007, `docs/api/following-changes.md` |
| **actor** | The person making the request that caused a change, whatever ran on their behalf; `null` for the system (a migration, a job) | ADR 0007 |
| **API token** | A person's credential for one workspace, for integrations and the mobile app: a bearer, scopes, an optional expiry | `api_tokens`, `packages/api/src/tokens/`, the Tokens page, ADR 0009 |
| **archive**, **restore** | A project's status, `active` or `archived`. An archived project is read-only and leaves the sidebar, default search results and the project list's Active tab; restoring brings it back | `core.project.archive`, `core.project.restore` |
| **bearer** | The secret part of an API token, `wdp_` and 40 characters, shown once when the token is made. We keep its sha256 and its **prefix** (first twelve characters) only | `packages/api/src/tokens/bearer.ts` |
| **board** | A project's tasks in two columns, Open and Done, with drag and drop, filters and a selection | `packages/client/src/views/BoardView.tsx`, `views/board/` |
| **command** | Something the palette offers, declared in a manifest. A server command is `POST /api/w/:ws/cmd/<id>` with `{"args": ...}`, run in one transaction | ADR 0002, `docs/runbooks/new-command.md` |
| **contract** | `docs/api/openapi.json`, written by `bin/dockctl openapi` from the source and held to it by `H6-openapi` | ADR 0010 |
| **core** | The built-in extension: projects and tasks. Always on, registered beside the core routes | `extensions/core/`, ADR 0001 |
| **digest** | The once-a-day email of notifications a person has not read in the app, sent by the worker | `packages/api/src/notifications/digest.ts`, ADR 0012 |
| **directory** | The platform's people (`directory.users`), read-only for the app. People are added and removed there, not in Workdock | `docs/runbooks/roles-and-permissions.md` |
| **directory sync** | Part of single sign-on, outside this repository: in workspaces linked to a directory group it writes `memberships` itself. Its changes are not in the activity log | `docs/runbooks/roles-and-permissions.md` |
| **dispatcher** | The extension host's table of server commands and the code that runs one: reads the subject, runs the handler, records the activity, in one transaction | `packages/api/src/extensions/host.ts` |
| **entity** | Anything the API answers with a `type` and an `id`. The client cache keeps one copy per `type:id` | ADR 0004, ADR 0006 |
| **extension** | A directory under `extensions/` with a manifest, server and client code. Every extension but core can be switched off per workspace | ADR 0001, `extensions/README.md` |
| **extension switch** | Whether an extension is on in a workspace: a row in `workspace_extensions`, no row means on. Ops set them with `bin/dockctl ext`, recorded in `ops_audit` | `docs/runbooks/extensions-ops.md` |
| **follower** | Code that runs after every recorded change, in its transaction: the search indexer and the notification rules | `packages/api/src/changes/follow.ts` |
| **gate** | `bin/dockctl verify`: the repository's rules (H1-H6), each with a finding naming the file. Must pass before anything ships | `tools/dockctl/verify.mjs`, `tools/dockctl/rules/` |
| **house error** | `{"error": "<code>"}` with a code from the shared list; anything else is a bug | `packages/shared/src/errors.ts`, ADR 0006 |
| **Inbox** | A person's notifications in a workspace, in the app (the button under the top bar and `/w/<slug>/inbox`) and in the API | `packages/client/src/views/InboxPage.tsx`, `docs/api/inbox-and-search.md` |
| **invalidate** | What a write does to the key families whose lists it changed: the store refetches their active queries in the workspace | ADR 0004, ADR 0016 |
| **key** (project) | A project's short code (`SITE`), upper case, unique in the workspace; shown before task references and used by `in:` in search. Keys can change: identify projects by id | `0003_projects.sql` |
| **key family** | The first part of a client query key (`tasks.byProject`, `comments.list`); writes invalidate families | `packages/client/src/cache/keys.ts` |
| **label** | A coloured name on tasks, per workspace. New labels without a colour get one from the reference list | `extensions/labels/`, `label_colors` |
| **macro** | A saved list of command steps a person runs as one, possibly shared with the workspace. A failed step undoes the earlier ones | `extensions/macros/` |
| **manifest** | An extension's `manifest.json`: its commands and routes, each with a permission; commands with `activity` and `invalidates` | `packages/shared/src/manifest.ts` |
| **member**, **membership** | A person in a workspace, with one role there | `memberships`, `GET /api/w/:ws/members` |
| **mention** | `@handle` in a comment, the part of a member's email before the `@`. Stored with the comment; tells the person | `packages/shared/src/commentText.ts`, ADR 0011 |
| **migration** | A numbered SQL file in `db/migrations/`, applied once in one transaction, never edited after. Data changes are migrations too | `docs/runbooks/migrations.md`, ADR 0008 |
| **notification** | A message to one person about one change someone else made; written in the change's transaction | `notification_outbox`, ADR 0012 |
| **ops console** | The `bin/dockctl` commands ops use on a workspace's behalf: read-only views, and a few writes, each recorded with its ticket | `docs/runbooks/ops-console.md` |
| **`ops_audit`** | The record of every change made through the ops console: who, what, which workspace, the ticket | migration 0009, `bin/dockctl activity --ops` |
| **palette** | The command palette (Ctrl+K): every command the person's role allows, of the extensions on in the workspace; also search hits | `packages/client/src/palette/`, ADR 0002 |
| **permission**, **permission map** | A named right (`tasks.write`) and the roles holding it. `can(role, permission)` is the only question anyone asks | `packages/shared/src/permissions.ts`, ADR 0003 |
| **production** | In an environment, the `workdock` database as the environment started: every workspace and its history. Your deploys upgrade it; `odyssey-reset` puts it back | README, `docs/runbooks/local-dev.md` |
| **reference data** | Tables the app reads and nobody edits in the app (`label_colors`), loaded by `deploy --component seed` | `db/seed/reference.sql` |
| **rehearsal** | `bin/dockctl deploy --rehearse`: your tree's database steps on a fresh copy of production (`--empty`: on a database with no data) | ADR 0008, `docs/runbooks/data-migrations-by-example.md` |
| **role** | `owner`, `admin`, `member` or `guest`, one per person per workspace, highest first | `packages/shared/src/roles.ts` |
| **sandbox** | The development workspace, `sandbox`, on the `dev.*@workdock.test` accounts. Loaded with `bin/dockctl dev seed`; never production | `db/dev/01_sandbox.sql` |
| **savepoint** | The part of a transaction `ext.attempt` runs a step in: a failed step is undone alone, with its activity, notifications and search documents | `inSavepoint` in `packages/api/src/db/tenant.ts` |
| **scope** | A permission an API token carries. A token may call what declares one of its scopes | ADR 0009, `docs/runbooks/token-scopes.md` |
| **search document** | An entity's text for search, kept by the change that wrote it; whether it is shown is read live | `search_documents`, `search_entries`, ADR 0013 |
| **session** | A person signed in in a browser: the `wd_session` cookie and its row in `sessions`. Ends at sign-out, at expiry, or with `bin/dockctl sessions end` | `packages/api/src/auth/session.ts`, `0006_sessions.sql` |
| **standup** | The extension that writes a task listing what was finished in the last day | `extensions/standup/` |
| **task drawer** | The side panel for one task (`?task=<id>`): title, state, assignee, labels, discussion, history | `packages/client/src/views/TaskDrawer.tsx` |
| **template** | A workspace's saved list of tasks a new project, or an existing one, is filled from | `extensions/templates/`, ADR 0011 |
| **TenantCtx** | What every repository function takes first: the workspace, the person, the connection or transaction | `packages/api/src/db/tenant.ts`, ADR 0005 |
| **UI contract** | The accessible names of the app's elements that the browser tests rely on | `docs/architecture.md`, "UI contract" |
| **via** | On an activity event, the outer command when one command ran another (a macro run, a template used), with what it worked on (`viaId`) | ADR 0007 |
| **watcher** | A person who follows a project and is told when it is archived or restored | `project_watchers`, ADR 0012 |
| **`when`** | A manifest's expression over the palette's context keys deciding whether a command is offered in the current view | `packages/client/src/palette/context.ts`, `docs/runbooks/new-command.md` |
| **worker** | `bin/dockctl worker`: the background job that sends digests; one at a time, by advisory lock | `tools/dockctl/worker.mjs` |
| **workspace** | One customer team's space: its people, projects, tasks and settings, addressed by slug (`/w/<slug>`, `/api/w/<slug>`) | `workspaces`, ADR 0005 |
| **`x-permission`**, **`x-activity`**, **`x-extension`** | The contract's annotations on each operation: the permission (and token scope) it needs, whether it is recorded, which extension serves it | ADR 0010 |

## Words we avoid

- **"user"** for a person in a workspace: they are a member. "User" is the directory's word.
- **"team"**, **"org"**, **"tenant"** in the product: it is a workspace. `TenantCtx` is the code's word
  for the same thing.
- **"delete"** for an archived project: archiving keeps everything and can be undone.
- **"admin"** for anyone who can manage things: say the role (`owner` or `admin`) or the permission.
