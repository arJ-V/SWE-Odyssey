# The Inbox and search through the API

For the mobile app and for personal tools (a chat bot that forwards your mentions, a launcher that
searches Workdock) that read a person's Inbox or search a workspace. How notifications are made and
which changes make them is ADR 0012; how search decides what to show, ADR 0013. Exact shapes are in
the contract, [`openapi.json`](openapi.json).

Both are read **as one person**: a token reads its owner's Inbox and searches with what its owner may
see. There is no way to read someone else's Inbox, by any credential.

## Scopes

| What | Scope | Who holds it |
|---|---|---|
| The Inbox, its count, marking read and unread, the person's preferences | `workspace.read` | everyone |
| Watching projects, the watched list | `projects.read` | everyone |
| Search | `projects.read` | everyone |

Watching a project and reading notifications change only the person's own state, so they need no
write scope and are not in the activity log.

## The Inbox

### Routes

| Request | Answers |
|---|---|
| `GET /api/w/:ws/notifications/count` | `{"type": "notification_count", "id": <slug>, "unread": n, "latestId": <id or null>}` |
| `GET /api/w/:ws/notifications` | The person's notifications, newest first. `unread=true`, `kinds=mention,assigned`, `before=<id>`, `limit` 1-100 (default 30) |
| `POST /api/w/:ws/notifications/read` | Marks read `{"ids": [...]}` (at most 200) or `{"upTo": "<id>"}` (everything up to and including that id); answers the new count |
| `POST /api/w/:ws/notifications/:id/unread` | Marks one unread again; answers the new count |
| `GET`, `PATCH /api/w/:ws/notifications/preferences` | `{"digest": "daily" \| "off", "muted": [<kinds>]}`; `PATCH` changes what it is given |
| `GET /api/w/:ws/watching` | The projects the person watches |
| `GET`, `PUT`, `DELETE /api/w/:ws/projects/:projectId/watch` | Whether the person watches a project, and how many people do; `PUT` watches, `DELETE` stops |

### Kinds

| `kind` | You are told when | Comes from |
|---|---|---|
| `mention` | someone mentions you in a comment (an edit tells only people it newly mentions) | the `comments` extension |
| `comment` | someone comments on a task assigned to you, without mentioning you | the `comments` extension |
| `assigned` | someone gives you a task, new or existing | core |
| `project_archived`, `project_restored` | a project you watch is archived or restored, however it was done | core |
| `role_changed` | someone changes your role in the app | core |

Nobody is told about their own changes. A kind that comes from an extension is left out of every
answer (the list, the count, marking read) while that extension is switched off in the workspace, and
is there again when it is switched back on; its notifications are kept. A muted kind is not written
for you at all, so unmuting does not bring back what was muted.

### A notification

It reads like a message: `title` is the task's title or the project's name, and `projectKey` the
project's key, *when the notification was written*; `excerpt` is the start of the comment for mentions
and comments. To show the thing as it is now, read it by its id: `entity` and `entityId` (and
`projectId`, `taskId`) say what to read. A notification whose comment was deleted afterwards no longer
shows its text.

`entity` and `entityId` are deliberately not `type` and `id`: a notification is not the entity, and a
client cache that files objects by `type` and `id` (ADR 0004, ADR 0016) must not mistake the snapshot
for the current task.

### Reading it well

- **Poll the count, not the list.** The app asks for the count once a minute while it is visible,
  and for the list only when the Inbox is opened. Do the same: when `latestId` changes, there is
  something new; then read the list with `unread=true`.
- **Mark read by `upTo`** after showing a page: one request, and nothing that arrived after the newest
  one you showed is marked.
- **The digest email** carries what was not read in the app (`digest: "daily"`). A bot that forwards
  mentions should mark them read when it has delivered them, or the person gets them twice: once from
  the bot, once by email.

```sh
cookie=$(bin/dockctl login dev.member@workdock.test)
curl -s -H "cookie: $cookie" http://127.0.0.1:8080/api/w/sandbox/notifications/count
curl -s -H "cookie: $cookie" "http://127.0.0.1:8080/api/w/sandbox/notifications?unread=true&limit=10" \
  | jq -r '.[] | [.id, .kind, .actorName, .title] | @tsv'
```

## Search

`GET /api/w/:ws/search?q=<words>` finds projects, tasks, comments and templates by what they say.

| Parameter | Meaning |
|---|---|
| `q` | 1-200 characters; the syntax below |
| `kinds` | Only these kinds, comma-separated: `project`, `task`, `comment`, `project_template` |
| `archived` | `true` to include archived projects and what is in them (`is:archived` in `q` does the same) |
| `limit`, `offset` | 1-50 hits per page (default 20); `offset` at most 500 |

The query, read by `packages/shared/src/searchQuery.ts` (the app uses the same reader):

- every word must match; the last word may be the start of one (`deplo` finds "deploy");
- `"quoted words"` match as a phrase; `-word` leaves out what contains it;
- `in:KEY` keeps one project's results; `kind:task` keeps one kind; `is:archived` includes archived
  projects.

Matching is literal: no stemming, so "archive" does not find "archived" unless typed as a start.

The answer: `query` (the words as read, without the filters), `hits` (best first: `kind`, `entityId`,
`title`, `snippet`, the project and task it is in, `rank`), `more` (ask again with a larger `offset`),
and `hidden`: the kinds that were not searched, because their extension is switched off in the
workspace. Say so to the person rather than showing an empty result.

Snippets mark the matched words with two private-use characters, U+E000 before and U+E001 after
(`SNIPPET_OPEN` and `SNIPPET_CLOSE` in `@workdock/shared`). No text a person writes can contain them;
replace them with your own markup, and escape the rest of the snippet as text.

What is shown is decided when the search runs, from the projects, tasks, comments and templates as
they are then: an archived project leaves the default results at once and comes back when it is
restored, however either happened.

```sh
curl -s -H "authorization: Bearer $token" \
  "http://127.0.0.1:8080/api/w/sandbox/search?q=footer%20in:SITE" \
  | jq -r '.hits[] | [.kind, .projectKey, .title] | @tsv'
```

## Errors

As everywhere (guide, section 5): `400 invalid` for a query that does not match its schema (an
unknown kind in a search's `kinds`, a `limit` out of range, an empty `q`; the Inbox's `kinds` filter
ignores names it does not know); `401` for a token that is no credential; `403
forbidden` for a token without the scope; `404 not_found` for a notification or project that is not
there for you.
