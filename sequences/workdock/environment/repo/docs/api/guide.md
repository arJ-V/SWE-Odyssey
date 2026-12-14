# The Workdock API: a guide

This is the guide for people who call Workdock's API from outside the app: the mobile team, and
anyone writing an integration with an API token. It explains how the API is organised, how to
authenticate, what each part does, and how to keep a script well behaved.

The exact shapes (every route, argument, field and status) are in the contract,
[`openapi.json`](openapi.json), which `bin/dockctl openapi` writes from the code (ADR 0010). When
this guide and the contract disagree, the contract is right and this guide has a bug.

The examples use the development sandbox: run `bin/dockctl serve`, load the sandbox with
`bin/dockctl dev seed`, and call `http://127.0.0.1:8080` as one of the `dev.*@workdock.test`
accounts. Nothing in this guide needs a real workspace.

Contents:

1. [How the API is organised](#1-how-the-api-is-organised)
2. [Authenticating](#2-authenticating)
3. [API tokens](#3-api-tokens)
4. [Scopes](#4-scopes)
5. [Errors](#5-errors)
6. [Reading](#6-reading)
7. [Writing: routes and commands](#7-writing-routes-and-commands)
8. [Extensions](#8-extensions)
9. [What is recorded about your requests](#9-what-is-recorded-about-your-requests)
10. [Examples](#10-examples)
11. [Good practice for integrations](#11-good-practice-for-integrations)
12. [For developers of the API: keeping the contract true](#12-for-developers-of-the-api-keeping-the-contract-true)

More guides:

- [Following changes](following-changes.md): keeping a copy of a workspace up to date from the
  activity log.
- [The Inbox and search](inbox-and-search.md): a person's notifications, watching projects, and search.
- The extensions' own READMEs for their commands and routes: `extensions/comments/README.md`,
  `extensions/templates/README.md`.

## 1. How the API is organised

- **JSON in, JSON out.** Requests with a body send `content-type: application/json`; answers are
  JSON, except the CSV downloads (section 8).
- **Workspaces by slug.** Almost everything is under `/api/w/<slug>/`, where `<slug>` is the
  workspace's short name as it appears in the app's URLs (`/w/sandbox/projects` in the app,
  `/api/w/sandbox/projects` in the API). A workspace you are not a member of answers `404
  not_found`, exactly like one that does not exist: the API does not tell outsiders which
  workspaces exist.
- **Entities.** Every object the API answers with an `id` also carries a `type` (`"project"`,
  `"task"`, `"membership"`, `"api_token"`, ...). Use `type` and `id` together as an object's identity:
  ids are unique within a type. The app's cache relies on this (ADR 0004) and so can yours.
- **Routes and commands.** Reads are plain routes (`GET /api/w/sandbox/projects`). Some writes are
  routes too (`POST /api/w/:ws/projects/:projectId/tasks`), but most changes are **commands**: the
  same commands the app's command palette runs, posted to `/api/w/<slug>/cmd/<command id>` with
  their arguments (section 7).
- **One transaction per write.** A command, and every route that changes data, either happens
  entirely or not at all.
- **Times** are ISO 8601 strings in UTC (`2026-03-02T09:15:00.000Z`).

The routes outside a workspace are few:

| Route | What |
|---|---|
| `GET /api/health` | `{"ok": true}` when the API is up. No credential |
| `POST /api/session`, `DELETE /api/session` | Sign in and out (the app's session; section 2) |
| `GET /api/me` | The signed-in person and their workspaces (sessions only) |
| `GET`, `PUT /api/v1/settings` | The workspace settings page's store (sessions only) |

## 2. Authenticating

There are two credentials. The app uses the first; everything else should use the second.

| | Session | API token |
|---|---|---|
| What | The `wd_session` cookie from `POST /api/session` | A bearer `wdp_...`, made on the Tokens page |
| Sent as | `cookie: wd_session=...` | `authorization: Bearer wdp_...` |
| Lasts | 12 hours | Until it expires (if it was given an expiry) or is revoked |
| Workspaces | Every workspace the person belongs to | The one workspace it was made in |
| May do | Everything the person's role allows | What the person's role allows, narrowed to the token's scopes |
| Routes | All | Routes under `/api/w/<its workspace>/` |
| For | The browser | The mobile app, scripts and integrations |

Rules worth knowing:

- A request that carries a `wd_session` cookie is treated as the browser's: its `authorization`
  header is not read. Do not send both.
- Outside `/api/w/<slug>/` a bearer is not a credential: `GET /api/me` with a token answers `401`,
  and `GET /api/health` answers as it always does.
- A token is a credential in its own workspace only. The same bearer sent to another workspace's
  routes answers `401 unauthenticated`, even if its owner belongs to that workspace too. Make one
  token per workspace.

Signing in with a session is for the app and for local development:

```sh
cookie=$(bin/dockctl login dev.admin@workdock.test)      # or POST /api/session {"email": ...}
curl -s -H "cookie: $cookie" http://127.0.0.1:8080/api/me
```

## 3. API tokens

### Making a token

On the app's **API tokens** page (the "API tokens" link in the top bar, `/w/<slug>/tokens`):

1. Give the token a name that says where it will live ("Help desk sync", "Alex's phone").
2. Choose when it expires: 30 days, 90 days, a year, or never.
3. Tick its scopes (section 4). "Read only" ticks every `*.read` scope your role holds.
4. **Create token**, then copy the token from the box. It is shown this once.

Or with the API, signed in with a session (a token cannot make tokens):

```sh
cookie=$(bin/dockctl login dev.member@workdock.test)
curl -s -H "cookie: $cookie" -H 'content-type: application/json' \
     -d '{"name": "Board sync", "scopes": ["projects.read", "tasks.write"], "expiresInDays": 90}' \
     http://127.0.0.1:8080/api/w/sandbox/tokens
```

The answer (`201`) holds the token and its bearer:

```json
{
  "token": {
    "type": "api_token",
    "id": "5b0c7d2e-0f4e-4a43-9a43-0d8f9c1f6a27",
    "name": "Board sync",
    "prefix": "wdp_Hk3TQ9xa",
    "scopes": ["projects.read", "tasks.write"],
    "userId": "0b8f3c55-6b9e-4f11-8d1a-2c7e5a9b4d10",
    "ownerName": "Dev Member",
    "createdAt": "2026-03-02T09:15:00.000Z",
    "expiresAt": "2026-05-31T09:15:00.000Z",
    "lastUsedAt": null,
    "revokedAt": null
  },
  "secret": "wdp_Hk3TQ9xa..."
}
```

`secret` is the bearer. Workdock keeps only its sha256 and its first twelve characters (`prefix`),
so nobody, an administrator included, can show it to you again. Store it where the integration
reads its secrets, never in source control, a URL or a log line. If it is lost, revoke the token
and make another.

What the request needs:

| Field | Rule |
|---|---|
| `name` | 1 to 80 characters, not blank |
| `scopes` | 1 to 32 permission names, each held by your role in this workspace now, and none of `tokens.*`. Anything else answers `400 {"error": "invalid", "scopes": [...]}` naming the ones refused |
| `expiresInDays` | 1 to 366, or `null` / absent for a token that does not expire |

### Using a token

```sh
token=wdp_...    # from the answer above
curl -s -H "authorization: Bearer $token" http://127.0.0.1:8080/api/w/sandbox/projects
```

A token acts for its owner, narrowed by its scopes: a request succeeds when the route's permission
is one of the token's scopes **and** the request would succeed for its owner. Everything the
request changes is in the activity log under its owner's name (section 9).

### Listing, inspecting and revoking

| Request | Who | What |
|---|---|---|
| `GET /api/w/:ws/tokens` | anyone (`tokens.use`) | Your live tokens, newest first |
| `GET /api/w/:ws/tokens?inactive=true` | anyone | Your revoked and expired tokens too |
| `GET /api/w/:ws/tokens?owner=all` | owners, admins (`tokens.manage`) | Everyone's tokens in the workspace |
| `GET /api/w/:ws/tokens/:tokenId/requests?limit=50` | the token's owner; owners and admins | The newest requests made with the token (1 to 200, default 50) |
| `POST /api/w/:ws/tokens/:tokenId/rotate` | the token's owner | A new token with the same name, scopes and lifetime (`201`, with its bearer); the old one is revoked |
| `DELETE /api/w/:ws/tokens/:tokenId` | the token's owner; owners and admins | Revokes it at once, and answers the revoked token |

Revoking is final and takes effect on the next request: the bearer answers `401` from then on.
Revoking a token that is already revoked answers it as it was. A token you may not see answers
`404`.

Each token in a list says when it was made, when it was last used (to the minute), when it
expires and whether it was revoked. The page marks live tokens unused for 90 days or more, and
counts them for owners and admins in "Everyone's": they are the first to revoke. The page shows the same, and "Requests of <name>" lists what
the token was used for, with the client that sent each request (its `User-Agent`): send a
`User-Agent` that names your integration and its version.

### Rotating

If a bearer may have leaked (a log line, a screenshot, a laptop), rotate the token: **Rotate** on
the page, or `POST /api/w/:ws/tokens/:tokenId/rotate` signed in as its owner. The answer is like
the one that makes a token: a new bearer, shown once, for a token with the same name, scopes and
lifetime. The old bearer answers `401` from that moment. Its scopes must still be held by your
role; when they are not (your role changed), make a new token with the scopes you may give.

### When people and workspaces change

A token belongs to a person in a workspace. When someone leaves a team, or a device or a laptop
goes missing, revoke their tokens: owners and admins see every token of the workspace on the page
("Everyone's") or with `?owner=all`. A token's scopes never grow: to give an integration more,
make a new token and revoke the old one.

## 4. Scopes

A scope is a permission name from the permission map (`packages/shared/src/permissions.ts`,
ADR 0003). A token may call a route or a command when its scopes include the permission that the
route or command declares; the contract lists it for every operation as `x-permission`.

You may give a token any permission your role holds in the workspace, except the token
permissions themselves. The scopes, by area:

| Scope | Roles that hold it | What it admits |
|---|---|---|
| `workspace.read` | everyone | `GET /api/w/:ws` (the workspace's name and slug); your Inbox and its preferences |
| `workspace.export` | owner, admin | The whole workspace's tasks as CSV (`GET /api/w/:ws/ext/export-csv/workspace.csv`) |
| `projects.read` | everyone | Projects, a project's tasks, your assigned tasks, the label list; comment threads and templates; search; watching projects ([inbox-and-search.md](inbox-and-search.md)) |
| `projects.rename` | owner, admin, member | `core.project.rename` |
| `projects.archive` | owner, admin | `core.project.archive`, `core.project.restore` |
| `tasks.write` | owner, admin, member | Creating and changing tasks: `POST .../projects/:projectId/tasks`, `PATCH .../tasks/:taskId`, `core.task.create`, `standup.summary` |
| `tasks.export` | owner, admin, member | One project's tasks as CSV |
| `labels.manage` | owner, admin, member | `labels.create`, `labels.delete`, `labels.attach`, `labels.detach` |
| `labels.purge` | owner, admin | `labels.purge` (every label of the workspace) |
| `members.read` | everyone | `GET /api/w/:ws/members` |
| `members.manage` | owner, admin | `PATCH /api/w/:ws/members/:userId` (roles) |
| `macros.use` | everyone | The macro list and `macros.save`, `macros.share`, `macros.delete`, `macros.run` |
| `settings.manage` | owner, admin | Changing the workspace's settings |
| `activity.read` | owner, admin, member | `GET /api/w/:ws/activity` |
| `access.read` | owner, admin | `GET /api/w/:ws/access-log` (section 9) |
| `comments.write` | everyone | `comments.add`, `comments.edit`, `comments.delete` (your own comments), `comments.react` |
| `comments.moderate` | owner, admin | Deleting someone else's comment with `comments.delete` |
| `templates.manage` | owner, admin, member | `templates.save`, `templates.update`, `templates.capture`, `templates.import`, `templates.delete` |
| `projects.create` | owner, admin, member | `templates.apply` (a new project from a template) |

Not scopes: `tokens.use` (make, list and revoke your own tokens) and `tokens.manage` (everyone's).
Tokens are managed by people who are signed in.

This table is for reading. The source is the permission map; the authority on which permission
an operation needs is the contract's `x-permission`. When a permission is added to the map, it
becomes a scope that roles holding it may give.

Choosing scopes:

- **Read-only integrations** (a dashboard, a backup, a sync into another tool) need the `.read`
  scopes of what they read, and `workspace.export` or `tasks.export` for CSV.
- **Writing integrations** add exactly the writes they make: a form that files tasks needs
  `projects.read` (to find the project) and `tasks.write`; nothing else.
- **`macros.use`** lets a token run macros, and a macro runs whatever steps it holds. Give it to a
  token only when running macros is the point of the integration.

## 5. Errors

Every error is JSON, `{"error": "<code>"}`, sometimes with more fields (`scopes`, `command`, ...).
The codes are those of `packages/shared/src/errors.ts`:

| Status | `error` | Meaning | What to do |
|---|---|---|---|
| 400 | `invalid` | The request does not match its schema: a missing or extra field, a wrong type, an unknown command argument, a value out of range | Compare it with the contract. Commands answer `{"error": "invalid", "command": "<id>"}` when a step's arguments are wrong |
| 401 | `unauthenticated` | No credential, or the token is malformed, unknown, revoked, expired or of another workspace | Check the header and the workspace in the path; make a new token if it was revoked |
| 403 | `forbidden` | The operation's permission is not among the token's scopes, or the person's role does not hold it | Make a token with the scope, if your role holds it; otherwise ask an admin |
| 403 | `extension_disabled` | The command belongs to an extension that is switched off in this workspace | Nothing to do from the API: the workspace's owners decide which extensions are on |
| 404 | `not_found` | No such workspace for you, or no such project, task, label, macro or token in it | Check the ids, and that the token's workspace is the one in the path |
| 409 | `already_archived` | Archiving a project that is archived | Treat as done |
| 409 | `has_open_tasks` | The workspace does not archive projects with open tasks, and this one has some | Close or move the tasks first, or ask an admin about the setting |
| 409 | `rolled_back` | A command that runs other commands (a macro) had a step fail, and everything it did was undone | Read the steps; fix the one that fails |
| 500 | `internal` | A bug on our side | Retry later; tell us the time and the route |

Telling the 4xx apart when a token "stops working":

- **401** on every request: the token is revoked or expired, or you are calling another workspace.
- **403** on some requests: the token lacks a scope, or its owner's role does not allow the
  operation.
- **404** on one workspace's routes with a session: you are not a member of it.

## 6. Reading

All of these take the workspace in the path and answer JSON. The contract has every field.

| Request | Scope | Answers |
|---|---|---|
| `GET /api/w/:ws` | `workspace.read` | The workspace (`type: "workspace"`, `id`, `slug`, `name`) |
| `GET /api/w/:ws/members` | `members.read` | Every member with their role (`type: "membership"`), by name |
| `GET /api/w/:ws/projects?status=active` | `projects.read` | Projects with their open-task count; `status=archived` for the archive (default `active`) |
| `GET /api/w/:ws/projects/:projectId` | `projects.read` | One project, by its id or by its key (`SITE`) |
| `GET /api/w/:ws/projects/:projectId/tasks` | `projects.read` | The project's tasks (`type: "task"`) with their labels; `:projectId` is the id |
| `GET /api/w/:ws/tasks?assignee=me` | `projects.read` | The tasks assigned to the token's owner in active projects |
| `GET /api/w/:ws/ext/labels/` | `projects.read` | The workspace's labels |
| `GET /api/w/:ws/ext/macros/` | `macros.use` | The owner's macros and the ones shared in the workspace |
| `GET /api/w/:ws/activity` | `activity.read` | The activity log, newest first (below) |

### The activity log

`GET /api/w/:ws/activity` answers the workspace's changes, newest first, 50 at a time (ADR 0007).
Each event has when (`at`), who (`actorId`, `actorName`; null for the system), the action (a
command id, or a route's action such as `tasks.update`), `via` when a command ran as a step of
another (a macro run), the entity and its id, and the values `before` and `after`.

| Parameter | Meaning |
|---|---|
| `limit` | 1 to 200 events (default 50) |
| `before` | Only events older than this event id: pass the last `id` of the previous page to page back |
| `since` | Only events at or after this time (ISO 8601) |
| `entity`, `entityId` | Only events about one kind of entity (`project`, `task`, ...) or one entity |

Paging through a day:

```sh
curl -s -H "authorization: Bearer $token" \
  "http://127.0.0.1:8080/api/w/sandbox/activity?since=2026-03-02T00:00:00Z&limit=200"
# then, while a page is full, again with &before=<the last id of the page>
```

## 7. Writing: routes and commands

### Tasks

| Request | Scope | Body | Answers |
|---|---|---|---|
| `POST /api/w/:ws/projects/:projectId/tasks` | `tasks.write` | `{"title": "...", "assigneeId": "<user id>" \| null}` | `201` and the new task |
| `PATCH /api/w/:ws/tasks/:taskId` | `tasks.write` | Any of `title`, `state` (`"open"` or `"done"`), `assigneeId` | The changed task |

Titles are 1 to 200 characters. Both are recorded in the activity log with the values before and
after.

### Roles

`PATCH /api/w/:ws/members/:userId` with `{"role": "member"}` (`members.manage`). Nobody gives a role
above their own or changes someone above them; both answer `403`.

### Commands

A command is posted with its arguments under `args`:

```sh
curl -s -H "authorization: Bearer $token" -H 'content-type: application/json' \
     -d '{"args": {"projectId": "<project id>"}}' \
     http://127.0.0.1:8080/api/w/sandbox/cmd/core.project.archive
```

and answers its result (`200`). Arguments the command does not know are refused (`400 invalid`).
A command runs in one transaction: if it fails, nothing it did stays. The server commands today:

| Command | Scope | `args` | Result |
|---|---|---|---|
| `core.project.rename` | `projects.rename` | `projectId`, `name` (1 to 120) | The project |
| `core.project.archive` | `projects.archive` | `projectId` | The project, archived; `409 already_archived` or `409 has_open_tasks` |
| `core.project.restore` | `projects.archive` | `projectId` | The project, active (restoring an active one is a no-op) |
| `core.task.create` | `tasks.write` | `projectId`, `title`, `assigneeId` (optional) | The task |
| `labels.create` | `labels.manage` | `name` (1 to 40), `color` (`#rrggbb`, optional: the next house colour) | The label |
| `labels.delete` | `labels.manage` | `labelId` | `{"deleted": true \| false}` |
| `labels.attach`, `labels.detach` | `labels.manage` | `taskId`, `labelId` | The task with its labels |
| `labels.purge` | `labels.purge` | none (`{}`) | `{"purged": <count>}` |
| `macros.save` | `macros.use` | `name`, `steps` (1 to 20 of `{"command", "args"}`) | The macro |
| `macros.share` | `macros.use` | `macroId`, `shared` | The macro (your own macros only) |
| `macros.delete` | `macros.use` | `macroId` | `{"deleted": ...}` (your own macros only) |
| `macros.run` | `macros.use` | `macroId` | `{"macroId", "steps"}`: the steps run, in order, in one transaction |
| `standup.summary` | `tasks.write` | `projectId` | A task listing what was finished in the last day |

The palette's other entries ("Go to project", the CSV exports) run in the browser and are not
commands of the API; the CSV files are routes (section 8).

Which commands the activity log records is in the contract (`x-activity`): `record` for changes
other people can see, `none` for a person's own state (saving a macro).

### Idempotency and retries

Commands are not idempotent in general: `core.task.create` twice makes two tasks. A retry after a
timeout should read first (did the task appear?) and then decide. Archiving and restoring are safe
to repeat: a second archive answers `409 already_archived`, a second restore the active project.

## 8. Extensions

Most commands come from extensions (`extensions/`), and a workspace can have an extension switched
off. A command of an extension that is off in the workspace answers `403 extension_disabled`; the
extensions on in each workspace are listed for signed-in people in `GET /api/me`.

The routes extensions declare in their manifests are public too. Their answers are the extension's
own and are not described by the contract's schemas:

| Route | Scope | Answers |
|---|---|---|
| `GET /api/w/:ws/ext/export-csv/workspace.csv` | `workspace.export` | Every task of the workspace, active and archived projects |
| `GET /api/w/:ws/ext/export-csv/projects/:projectId.csv` | `tasks.export` | One project's tasks |
| `GET /api/w/:ws/ext/labels/` | `projects.read` | The labels (JSON) |
| `GET /api/w/:ws/ext/macros/` | `macros.use` | The macros you may run (JSON) |

The CSV files are `text/csv; charset=utf-8`, sent as they are produced (a large workspace streams):
one header line, then one line per task, with the columns `project`, `id`, `title`, `state`,
`assignee` and `labels` (label names separated by `;`, in the workspace's label order). Lines end
with CRLF; fields with a comma, a quote or a line break are quoted.

```sh
curl -s -H "authorization: Bearer $token" -o sandbox.csv \
     http://127.0.0.1:8080/api/w/sandbox/ext/export-csv/workspace.csv
```

## 9. What is recorded about your requests

Two logs, for two questions.

- **The activity log** (ADR 0007) answers *what changed*: every change people can see in the
  workspace, with the person who made the request as the actor. A change made with a token is
  recorded under the token's owner. Making, rotating and revoking tokens are recorded there too
  (`tokens.create`, `tokens.rotate`, `tokens.revoke`), without the bearer.
- **The access log** (ADR 0009) answers *who asked, and how*: every request made with a token,
  and every request to a command or an extension route however it was authenticated, with the
  person, `auth` (`session` or `token`), the token, the route, the path, the status and the
  client's `User-Agent`, refused requests included. You see your own token's lines on the Tokens
  page and with `GET /api/w/:ws/tokens/:tokenId/requests`; owners and admins see every token's,
  and the whole workspace's log (`access.read`).

A token also records when it was last used (to the minute), shown on the Tokens page.

### Reading the access log

`GET /api/w/:ws/access-log` (`access.read`: owners and admins, or a token with that scope, for a
security tool that collects it) answers the newest entries first, 50 at a time. Each entry
(`type: "access_entry"`) has when, who (`userId`, `userName`), `auth`, the token (`tokenId`, and its
name and prefix as they are now), the method, the route as registered, the path, the status and
the `User-Agent`.

| Parameter | Meaning |
|---|---|
| `limit` | 1 to 200 entries (default 50) |
| `before` | Only entries older than this entry id (paging, as for the activity log) |
| `since` | Only entries at or after this time (ISO 8601) |
| `auth` | `token` or `session` |
| `userId`, `tokenId` | One person's requests, or one token's |

Everything a token did in the last week, for example:

```sh
curl -s -H "cookie: $cookie" \
  "http://127.0.0.1:8080/api/w/sandbox/access-log?auth=token&since=2026-03-02T00:00:00Z&limit=200" \
  | jq -r '.[] | [.at, .userName, .tokenName, .method, .path, .status] | @tsv'
```

On the Tokens page, owners and admins find the same under "Access log".

## 10. Examples

### curl: file a task from a form

```sh
token=wdp_...                                  # scopes: projects.read, tasks.write
base=http://127.0.0.1:8080/api/w/sandbox
project=$(curl -s -H "authorization: Bearer $token" "$base/projects/SITE" | jq -r .id)
curl -s -H "authorization: Bearer $token" -H 'content-type: application/json' \
     -d '{"title": "Broken link on the pricing page"}' "$base/projects/$project/tasks"
```

### Node: a nightly export with a summary

```js
// node export.mjs   (WORKDOCK_TOKEN: a token with workspace.export and projects.read)
import { writeFile } from "node:fs/promises";

const base = "http://127.0.0.1:8080/api/w/sandbox";
const headers = { authorization: `Bearer ${process.env.WORKDOCK_TOKEN}` };

async function get(path) {
  const response = await fetch(base + path, { headers });
  if (!response.ok) {
    const body = await response.json().catch(() => ({}));
    throw new Error(`${path}: ${response.status} ${body.error ?? ""}`);
  }
  return response;
}

const csv = await (await get("/ext/export-csv/workspace.csv")).text();
await writeFile(`sandbox-${new Date().toISOString().slice(0, 10)}.csv`, csv);
const projects = await (await get("/projects")).json();
const open = projects.reduce((sum, project) => sum + project.openTaskCount, 0);
console.log(`${projects.length} active projects, ${open} open tasks`);
```

### Python: follow the activity log

```python
# python3 follow.py   (WORKDOCK_TOKEN: a token with activity.read)
import json, os, time, urllib.request

BASE = "http://127.0.0.1:8080/api/w/sandbox"
HEADERS = {"authorization": "Bearer " + os.environ["WORKDOCK_TOKEN"]}

def get(path):
    request = urllib.request.Request(BASE + path, headers=HEADERS)
    with urllib.request.urlopen(request) as response:
        return json.load(response)

seen = None
while True:
    events = get("/activity?limit=50")
    for event in reversed(events):
        if seen is not None and int(event["id"]) <= seen:
            continue
        print(event["at"], event["actorName"] or "System", event["action"], event["entity"], event["entityId"])
    if events:
        seen = max(int(event["id"]) for event in events)
    time.sleep(60)
```

### Revoking every token of someone who left

Signed in as an owner or admin:

```sh
cookie=$(bin/dockctl login dev.owner@workdock.test)
base=http://127.0.0.1:8080/api/w/sandbox
for id in $(curl -s -H "cookie: $cookie" "$base/tokens?owner=all" \
            | jq -r '.[] | select(.ownerName == "Dev Member Two") | .id'); do
  curl -s -X DELETE -H "cookie: $cookie" "$base/tokens/$id" | jq -r '.name + " revoked"'
done
```

## 11. Good practice for integrations

- **One token per integration and per workspace**, named after where it runs. When one leaks you
  rotate or revoke one thing, and the access log tells you which.
- **Send a `User-Agent`** naming the integration and its version (`helpdesk-sync/2.3`). It is in the
  access log beside every request the token makes.
- **The fewest scopes that work.** Start read-only; add a write scope when the integration writes.
- **Give tokens an expiry** unless the integration is maintained and watched. Put the renewal in
  the integration's runbook.
- **Keep bearers out of URLs, logs and source control.** Workdock only reads them from the
  `authorization` header, so there is never a reason to put one in a URL.
- **Handle 401 by stopping**, not by retrying: a revoked token does not come back. Handle `409`
  according to its code (section 5), and `5xx` with a backoff.
- **Identify entities by `type` and `id`**, and projects in URLs by id. Keys and names change.
- **Read the contract**, `docs/api/openapi.json`, rather than an old response. New fields appear in
  answers without notice (ADR 0010); ignore the ones you do not know.

## 12. For developers of the API: keeping the contract true

- After changing a route, a command, a manifest or a shared schema, run `bin/dockctl openapi` and
  commit `docs/api/openapi.json` with the change. `bin/dockctl verify` fails (`H6-openapi`) while
  the committed contract differs from the tree, naming each operation or schema that differs.
- The generator reads the source and does not run it, so schemas are written in the forms it
  evaluates: `Type.*` calls, consts, imports, helper functions whose body is one `return`, and
  `.map` over a constant list. Anything else is reported at its file and line.
- Name a new entity's schema `<Name>Schema` in `packages/shared/src/schemas/` (ADR 0006): it
  becomes the component `<Name>` that clients generate a type from. Its `/** ... */` comment, and
  those on its properties, become the contract's descriptions: they are what integrators read, so
  say what a field means and its units, not how it is computed.
- `bin/dockctl openapi --check` lists what differs without writing anything.
- A new route declares its permission (ADR 0003); that permission is the scope a token needs for
  it. Decide whether a new permission may be a token scope at all (`UNSCOPED_AREAS` in
  `packages/shared/src/schemas/token.ts`).
- Breaking changes need the mobile team's agreement and a changelog line (ADR 0010,
  "Compatibility").
