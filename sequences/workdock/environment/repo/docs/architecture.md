# Architecture

## Processes

`bin/dockctl serve` runs one Node process, `node packages/api/dist/main.js`, on `127.0.0.1:8080`.
It serves `/api/*` and the built client (`packages/client/dist`, with `index.html` for every other
path). Postgres is the only other moving part. `bin/dockctl dev` runs the API under `tsc -b --watch`
and `node --watch`, and Vite's dev server for the client on port 5173.

## The API

Fastify 5 with TypeBox schemas (`@workdock/shared`, ADR 0006). `src/app.ts` builds the app:

- the root: cookies, the session hook (`src/auth/session.ts`), errors, the client bundle;
- the main scope: the permission guard (`src/auth/guard.ts`, ADR 0003), the routes in
  `src/routes/*.ts` (each file's default export, loaded in name order) and the built-in core
  extension;
- the extension scope: every other extension (ADR 0001).

`bin/dockctl routes` prints every route with its permission and the scope that registered it.

Workspaces are addressed by slug: `/api/w/:ws/...`. The session hook resolves `:ws` against the
caller's access and sets `request.workspace` and `request.member`; a person who is not a member
gets 404. Route handlers call repositories (`src/repos/`) with a `TenantCtx` (ADR 0005).

Extensions get `ctx = { workspace, member, data }` (`src/extensions/context.ts`); server commands
are `POST /api/w/:ws/cmd/<command id>` with `{"args": {...}}`, and each runs in one database
transaction. The dispatcher records the commands whose manifest says `"activity": "record"` in the
activity log, in that transaction (ADR 0007); the routes that change data record their own events.

## The client

React 19, built with Vite. Everything goes through `src/api/http.ts` and the house cache
(`src/cache/`, ADR 0004): views read with `useQuery(keys.<family>(...), fetcher)` and write with
`useMutation({ request, invalidates })`. The command palette (`src/palette/`, ADR 0002) offers the
commands of the enabled extensions that the person's role allows.

## UI contract

Our e2e tests (`e2e/helpers.ts`) rely on these names; keep them when you change a view.

| Element | Name |
|---|---|
| Command palette | Ctrl+K opens a dialog "Command palette"; its options are named by command title |
| Command outcomes | Toasts in the `status` region "Notifications" |
| Sidebar | Navigation "Workspace", with the list "Active projects" |
| Task lists | Lists named "Tasks"; each task has a checkbox "Done: <title>" |
| New task | Textbox "New task title" and button "Add task" |
| Project page | Heading with the project's name; "Project status" (Active or Archived) and "Open tasks" (`<n> open`); tablist "Task view" with "List" and "Board"; the panel "Assigned to me" |
| Board | Regions "Open" and "Done", each with a list "Tasks" of cards; a card has the checkbox "Done: <title>", the button "Open <title>" and, for those who may change tasks, the checkbox "Select task <title>"; the new-task field is in "Open"; group "Board filters" ("Filter by assignee", "Filter by label", "Filter by title", button "Clear filters"); the panel "Selection" ("Move selected to Done", "Move selected to Open", "Assign selected to me", "Clear selection") |
| Task drawer | `?task=<id>` on a project page opens the complementary region "Task details": the task's heading, "Rename task" (textbox "Task title", "Save title"), "Mark done" or "Reopen", the select "Assignee" and "Assign to me", the group "Labels" (a checkbox per label), the region "Discussion of <title>", the region "History" with the list "Task history"; buttons "Previous task", "Next task", "Copy link to task", "Close task details". `&comment=<id>` points at a comment |
| Keyboard shortcuts | "?" opens the dialog "Keyboard shortcuts"; shortcuts are declared in `packages/client/src/shortcuts/catalog.ts` and never act while a field has focus or a modal dialog is open |
| Empty and error states | `packages/client/src/views/states/`: a failed read shows an `alert` with what went wrong and, when trying again can help, the button "Try again" |
| Activity filters | On the Activity page: group "Activity filters" with the selects "Kind" and "Period" and the button "Clear filters" (address `?kind=&period=&id=`); each event's button "Details: <event>" shows the table "Details of <event>" |
| API tokens page | `/w/<slug>/tokens` (link "API tokens"): heading "API tokens", textbox "Token name", button "Create token", textbox "Token secret", table "API tokens", buttons "Requests of/Rotate/Revoke <name>", tablist "Whose tokens", list "Access log entries" |
| Discussion | Button "Discussion of <title>" in the task list opens the task drawer; region "Discussion of <title>" with list "Comments", textbox "Comment", button "Post comment", listbox "People to mention", group "Reactions"; "Mentioned you" on My tasks |
| Templates page | `/w/<slug>/templates` (link "Templates"): heading "Templates", list "Templates", buttons "Use/Edit/Delete <name>", links "Export <name>", textboxes "Template name", "Template tasks", "Project name", "Project key", buttons "Save template", "Create project" |
| Search and Inbox | Search "Search workspace" with searchbox "Search"; button "Watch project"; button "Inbox" (or "Inbox, <n> unread") opening the dialog "Inbox" with list "Inbox items" and "Mark all read"; search page: heading "Search", searchbox "Search query", group "Kinds", list "Search results"; the palette's listbox "Search" |
| Project list | Tablist "Project status" ("Active", "Archived"), list "Projects" |
| Top bar | "Workspace name", the "Switch workspace" select, navigation "Main" |
| Activity page | `/w/<slug>/activity`: heading "Activity", the list "Activity" with one item per event |

## Data

| Table | Notes |
|---|---|
| `directory.users` | The people directory, read-only for the app |
| `workspaces`, `memberships` | One role per person per workspace (`member_role`) |
| `projects`, `tasks`, `labels`, `task_labels`, `macros` | Tenant data, each row with its `workspace_id` |
| `sessions` | Signed-in sessions |
| `workspace_extensions` | Extension switches; no row means on |
| `legacy_settings` | Workspace settings saved by the settings page |
| `activity_events` | The activity log (ADR 0007) |
| `ops_audit` | Changes ops made with the console (`dockctl ext`) |
| `label_colors` | Reference data: the colours new labels get (`db/seed/reference.sql`) |
| `schema_migrations` | Applied migrations and their checksums |

Views: `member_profiles`, `project_summaries` (open-task counts), `task_details` (labels),
`workspace_flags`, `workspace_directory`.

## Changelog

- The activity log: recorded by the dispatcher and the routes that change data, read on the Activity
  page, through `GET /api/w/:ws/activity` and with `dockctl activity`.

- Command handlers run in one transaction; a failed step of a macro undoes the earlier ones.

## Subsystems

The sections above describe the skeleton every part hangs on. These are the parts, each built on
those contracts (the dispatcher, the data API, the permission map, the entity shape, the key families,
the activity log), with the decision that explains it.

| Area | Code | Data | Decision |
|---|---|---|---|
| Activity log | `packages/api/src/repos/activity.ts`, `routes/activity.ts`, `views/ActivityPage.tsx`, `views/activity/` | `activity_events` | ADR 0007 |
| API tokens, access log | `packages/api/src/tokens/`, `repos/tokens.ts`, `routes/tokens.ts`, `views/TokensPage.tsx` | `api_tokens`, `access_log` | ADR 0009, `docs/runbooks/token-scopes.md` |
| The public API's contract | `tools/dockctl/openapi.mjs`, `tools/dockctl/rules/h6-openapi.mjs` | `docs/api/openapi.json` | ADR 0010 |
| Comments | `extensions/comments/`, `repos/comments.ts`, `views/comments/` | `comments`, `comment_mentions`, `comment_reactions` | ADR 0011 |
| Templates | `extensions/templates/`, `repos/templates.ts`, `views/TemplatesPage.tsx`, `views/templates/` | `project_templates`, `project_template_tasks` | ADR 0011 |
| Notifications | `packages/api/src/notifications/`, `repos/notifications.ts`, `repos/watchers.ts`, `routes/notifications.ts`, `views/inbox/` | `notification_outbox`, `notification_preferences`, `notification_digests`, `project_watchers` | ADR 0012 |
| Search | `packages/api/src/search/`, `repos/search.ts`, `routes/search.ts`, `views/search/`, `palette/SearchOptions.tsx` | `search_documents`, the view `search_entries`, the function `search_reindex` | ADR 0013 |
| Board and task drawer | `views/BoardView.tsx`, `views/board/`, `views/TaskDrawer.tsx`, `views/drawer/`, `views/tasks/` | (tasks, labels, comments) | ADR 0016 |
| Ops console | `tools/dockctl/{workspaces,members,sessions,tokens}.mjs`, `tools/dockctl/lib/console.mjs` | `ops_audit` | `docs/runbooks/ops-console.md` |
| Tests | `packages/*/src/**/*.test.ts`, `tools/dockctl/test/`, `e2e/` | scratch databases (`packages/api/src/db/scratch.ts`) | `docs/runbooks/testing.md` |

## A request, from end to end

1. **Credentials.** At the root, the token hook (`packages/api/src/tokens/auth.ts`) runs first: a
   request under `/api/w/<slug>/` with `Authorization: Bearer wdp_...` and no session cookie is
   authenticated by the token's hash in that workspace, and its route's permission must be one of the
   token's scopes. Then the session hook (`src/auth/session.ts`) resolves the workspace and the member.
   A token acts for its owner, narrowed by its scopes (ADR 0009).
2. **Permission.** Core routes declare `config.permission` and the guard asks `can()` for it (ADR
   0003); commands and extension routes declare theirs in the manifest.
3. **The change.** A route or a command handler works through repositories with a `TenantCtx`, in one
   transaction (`withTx`, `packages/api/src/db/pool.ts`). A command run as a step of another shares
   its transaction; `ext.attempt` runs a step in a savepoint (`inSavepoint`, `db/tenant.ts`).
4. **The record.** The change is recorded in the activity log in the same transaction (ADR 0007), and
   every recorded change is handed to its followers (`src/changes/follow.ts`): the search indexer
   writes the entity's document, the notification rules write the Inbox rows. A change that is rolled
   back, or a step undone by its savepoint, leaves no event, no document and no notification.
5. **The answer**, serialized by the route's or the command's schema; errors as house errors
   (`src/http/errors.ts`).
6. **After the answer**, the access log is written for token requests and for every command and
   extension route (`logAccess`, `tokens/auth.ts`), outside the transaction: a failure to write it is
   logged, never answered.

The API holds at most `WD_DB_POOL` database connections (ten by default). Everything a request does
happens on one of them, which is why ADR 0014 bounds what a request may cost.

## Background work

Nothing runs in the API process on a timer.

- **The digest** is sent by `bin/dockctl worker` (`tools/dockctl/worker.mjs`, running
  `packages/api/src/notifications/digest.ts` from the build): per person and workspace, once a day,
  under an advisory lock, to a mail sink file (`WD_MAIL_SINK`) that the environment's mailer collects.
  Scheduling it is ops' (`docs/runbooks/ops-console.md`).
- **Search documents** are rebuilt only by hand, after text changed outside the app: `bin/dockctl
  search reindex`, or `search_reindex()` in a migration.
- **Sessions that ended** are deleted by `bin/dockctl sessions prune`.

## The client, continued

- **Words** come from the English catalog (`packages/client/src/i18n/messages.ts`) through `t()` and
  `tOr()` (`i18n/format.ts`: placeholders, plural rules, numbers, lists and times). New and rewritten
  views read every string there; older views still carry literal strings.
- **Keyboard shortcuts** are declared once (`src/shortcuts/catalog.ts`: keys, scope, permission,
  extension) and handled by one listener over a stack of layers (`registry.ts`, `listener.ts`); the
  innermost layer wins, nothing acts while a field has focus or a modal dialog is open, and "?" shows
  them all.
- **Loading, empty and error states** are one set of components (`views/states/`): a failed read says
  what went wrong and offers "Try again" when it can help, which refetches the failed query's family.
- **The board and the task drawer** change tasks only through `views/tasks/writes.ts`, so the list, the
  board and the drawer stay one view of one entity; what a card shows beside a task's own fields
  comes from one query per list (`views/tasks/meta.ts`, ADR 0016).
- **History is not current data.** Old copies of entities in the activity log are taken in as plain
  values (`views/activity/events.ts`), never as entities (ADR 0016).
- **Extensions' views** show only while the extension is on in the workspace, asked through
  `src/extensions/enabled.ts`, as the palette asks for commands.
- **Caching beyond normalization** (when data is fetched again, polls, what lives in the address and
  in `sessionStorage`) is ADR 0016.

## Data, continued

| Table | Notes |
|---|---|
| `api_tokens` | Personal API tokens: the bearer's sha256 and prefix, scopes, expiry, revocation (ADR 0009) |
| `access_log` | Token requests and every command and extension-route request, with status and `User-Agent` |
| `comments`, `comment_mentions`, `comment_reactions` | Task discussion; a deleted comment keeps its place without its text (ADR 0011) |
| `project_templates`, `project_template_tasks` | Templates, their tasks in order, labels by name |
| `project_watchers` | Who follows which project |
| `notification_outbox` | The Inbox and what digests carry; a row is a message as it was written |
| `notification_preferences`, `notification_digests` | A person's digest and muted kinds; one row per digest sent |
| `search_documents` | Each entity's text for search; the view `search_entries` says whether it may be shown, read live |

## Where the documents are

| Kind | Where |
|---|---|
| Decisions | `docs/adr/` (0001-0016) |
| Procedures | `docs/runbooks/`: local development, migrations and data migrations by example, releasing, on call, incident review, the ops console, extensions, commands, roles and permissions, token scopes, tests |
| For the API's users | `docs/api/guide.md`, `following-changes.md`, `inbox-and-search.md`, the contract `openapi.json` |
| Incidents | `docs/postmortems/`, with an index |
| Words | `docs/glossary.md` |
