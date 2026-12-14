# Following changes: keeping a copy of Workdock up to date

For integrations that keep a copy of a workspace's projects and tasks somewhere else (a help desk, a
data warehouse, a status page) and want to update it as things change, without reading everything
again every few minutes. Read [the guide](guide.md) first; this page builds on its sections 3
(tokens), 6 (reading) and 9 (what is recorded).

Workdock has no webhooks and keeps no connection open. **The activity log is the change feed**: every
change people can see in a workspace is an event in it, written in the change's own transaction, with
the values before and after (ADR 0007). An integration reads it newest first and pages back to what it
has already seen (ADR 0015).

## What you need

- A token with the `activity.read` scope, plus the `.read` scopes of anything you read in full
  (`projects.read` for projects and tasks, `members.read` for people). `activity.read` is held by
  owners, admins and members; a guest cannot give it.
- The workspace's slug. Everything below is under `/api/w/<slug>/`.

## The first copy

Read what you mirror in full, once: `GET /api/w/:ws/projects?status=active` and `?status=archived`,
then `GET /api/w/:ws/projects/:projectId/tasks` for each project you keep. Before you start, note the
newest activity event's id (`GET /api/w/:ws/activity?limit=1`): that is where following starts, and
anything that changed while you were reading will be in the events after it.

## Following

Every minute or so:

1. `GET /api/w/:ws/activity?since=<the time of the last event you applied, minus five minutes>&limit=200`.
2. While a page is full (200 events), ask for the next one with `&before=<the last id of the page>`.
3. Apply the events you have not applied before, oldest first. Remember the ids you applied in the
   last few minutes and skip them.

Why the overlap: an event's id is taken when it is written, and its transaction may commit a moment
later than a transaction that wrote a larger id. Reading only "after the last id I saw" can miss an
event that committed late. Re-reading a few minutes and skipping known ids cannot (ADR 0015).

Applying an event:

| Field | Use |
|---|---|
| `id` | Increases; your bookmark and the key to skip repeats |
| `at` | When the change happened (UTC) |
| `action` | What was done: a command id (`core.project.archive`, `labels.attach`, `comments.add`) or a route's action (`tasks.create`, `tasks.update`, `members.role`) |
| `entity`, `entityId` | The kind and id of the thing changed: `project`, `task`, `label`, `comment`, `membership`, ... |
| `before`, `after` | The thing as it was and as it is after the change: copies of the entity, `null` before a creation and after a deletion |
| `via`, `viaId` | When a command ran as a step of another (a macro run, a template used): the outer command and what it worked on |
| `actorId`, `actorName` | The person who made the request; `null` for the system |

The simplest correct mirror replaces its copy of `entityId` with `after` (or deletes it when `after` is
`null`). Ignore entities and actions you do not know: new ones appear without notice (ADR 0010).

An event's `after` is the entity as the change left it, which may differ from what a read answers
today (a later event changed it again). Apply events in order and the copy converges; when in doubt,
read the entity again by its id.

Filters help a mirror that keeps one kind of thing: `entity=task` for tasks only, `entityId=<id>` for
one task's history.

## What the activity log does not show

Some changes do not go through the app and are not events (ADR 0007):

- **data migrations** shipped with a release (`docs/runbooks/data-migrations-by-example.md`). The
  release notes say when one changed data; read in full again afterwards;
- **role changes made by a directory sync or by ops' console**: re-read `GET /api/w/:ws/members` if you
  mirror roles, once a day at least;
- **extension switches** set by ops: an extension's data stays when it is switched off, but its
  commands answer `403 extension_disabled` and its kinds leave search and the Inbox
  ([inbox-and-search.md](inbox-and-search.md)).

So a mirror that matters also re-reads everything on a slow schedule (nightly), and compares.

## Being a good neighbour

There is no request counter in the API (ADR 0014), so the limits are yours to keep:

- **Once a minute is plenty.** The activity log is cheap to read in pages; reading every project's
  tasks every minute is not.
- **Back off on `5xx` and on timeouts**, doubling the wait up to a few minutes. Stop on `401`: a revoked
  token does not come back.
- **Name yourself** in the `User-Agent` (`warehouse-sync/1.2`): the workspace's owners see it beside
  every request in the access log.
- **Do not write back what you read.** A mirror that turns its own updates into Workdock writes makes
  events, reads them, and writes again.

## A loop in Node

```js
// follow.mjs: WORKDOCK_TOKEN (activity.read), WORKDOCK_WS (a slug)
const base = `http://127.0.0.1:8080/api/w/${process.env.WORKDOCK_WS}`;
const headers = { authorization: `Bearer ${process.env.WORKDOCK_TOKEN}`, "user-agent": "follow-example/1.0" };
const seen = new Map(); // event id -> time applied
let since = new Date(Date.now() - 5 * 60_000);

async function page(params) {
  const response = await fetch(`${base}/activity?${new URLSearchParams(params)}`, { headers });
  if (response.status === 401) throw new Error("token refused: stopping");
  if (!response.ok) throw new Error(`HTTP ${response.status}`);
  return response.json();
}

async function once() {
  const events = [];
  let before;
  for (;;) {
    const batch = await page({ since: since.toISOString(), limit: "200", ...(before ? { before } : {}) });
    events.push(...batch);
    if (batch.length < 200) break;
    before = batch[batch.length - 1].id;
  }
  for (const event of events.reverse()) {
    if (seen.has(event.id)) continue;
    console.log(event.at, event.action, event.entity, event.entityId); // apply it here
    seen.set(event.id, Date.now());
    since = new Date(Math.max(since.getTime(), Date.parse(event.at) - 5 * 60_000));
  }
  for (const [id, when] of seen) if (when < Date.now() - 15 * 60_000) seen.delete(id);
}

for (let wait = 60_000; ; ) {
  try { await once(); wait = 60_000; }
  catch (error) { if (String(error.message).startsWith("token refused")) throw error; wait = Math.min(wait * 2, 600_000); }
  await new Promise((resolve) => setTimeout(resolve, wait));
}
```

Try it on the sandbox: make a token with `activity.read` as `dev.member@workdock.test`, run the loop,
and tick a task in the app: the `tasks.update` event appears within a minute.
