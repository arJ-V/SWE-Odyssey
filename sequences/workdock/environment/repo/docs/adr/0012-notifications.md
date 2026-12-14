# ADR 0012: Notifications

Status: accepted

## Context

People found out about work that concerned them by looking: a mention sat in a thread until someone
opened the task, a task assigned to a person showed up in "My tasks" only if they went there, and
the people who cared about a project learned it had been archived when they could no longer find
it. The asks were always the same three: tell me when someone mentions me, when someone gives me
something to do, and when something I follow changes. And not by email for everything: once a day
is enough for what I have not already seen.

Two earlier attempts went wrong in instructive ways. A version that sent mail from the command
handlers told people about changes that were then rolled back (a macro whose later step failed), and
nobody could say which handler sent what. A version that polled the activity log from a job told
people minutes late and twice after every restart.

## Decision

**Notifications follow the activity log, in the change's transaction.** The activity log (ADR 0007)
is the one place every change people can see passes through: the dispatcher records commands, and
the routes that change data record their own events. `repos/activity.ts` hands every event it
records to `changes/follow.ts`, which offers it to the notification rules
(`packages/api/src/notifications/notify.ts`) and the search index (ADR 0013), on the same TenantCtx.
So:

- a change that is rolled back tells nobody. A step that `ext.attempt` undoes takes its
  notifications with it (the savepoint covers them), while the steps that went through keep theirs;
- the notification's actor is the activity event's actor, the person making the request;
- a command declared `"activity": "none"` tells nobody: it changes nothing anyone else sees;
- handlers never write notifications, as they never write activity.

**The rules.** Nobody is told about their own change.

| Kind | Who is told | When |
|---|---|---|
| `mention` | each person a comment mentions | the comment is written; an edit tells only the people it newly mentions |
| `comment` | the person the task is assigned to, if not mentioned | someone else comments on the task |
| `assigned` | the new assignee | a task is made with, or changed to, an assignee other than the one it had |
| `project_archived`, `project_restored` | the project's watchers | its status changes, by any command (one archive, a macro step, a bulk archive: one notification per project per watcher) |
| `role_changed` | the person | a manager changes their role in the app (the directory sync's own writes are not in the activity log, so they tell nobody) |

Deleting a comment takes back what was said about it (`withdraw`): its text is not shown again, in
the Inbox or in a digest.

**Watchers.** `project_watchers` holds who follows which project. People watch the projects they
make (a template's new project) and any project they choose to (`PUT|DELETE
/api/w/:ws/projects/:projectId/watch`, the "Watch project" button). Watching is a person's own state:
it is not recorded as activity.

**The outbox.** `notification_outbox` (migration 0015) is both the Inbox and what the digest sends.
A row is a message: its title and excerpt are what the task, project or comment said when it was
written, with the project's key as it was then. It is read in the app (`read_at`) or carried by a
digest (`digest_id`). People who are no longer members of the workspace are not written to; kinds a
person muted (`notification_preferences.muted`) are not written for them at all.

**Reading.** The Inbox routes (`packages/api/src/routes/notifications.ts`) answer only for the person
asking: the list (newest first, paged by id), the unread count, marking read (by ids, or everything up
to the newest one seen) and unread, the preferences, and the watched projects. Kinds that come from an
extension (mentions and comments: `comments`) are left out of every answer while that extension is
off for the request, and are there again when it is on; their rows are kept. The app asks for the
count once a minute while it is visible (it keeps no connection open), and for the list only when the
Inbox is open.

**The digest.** `dockctl worker` (`tools/dockctl/worker.mjs`, running
`packages/api/src/notifications/digest.ts` from the build) sends, per person and workspace, at most
one email a day: the notifications they have not read and no digest has carried, from the last seven
days, leaving the last ten minutes for the next run (the person may still read them in the app). A
person whose digest is `off` gets none; kinds of a switched-off extension wait. The job holds an
advisory lock, so two workers never send the same digest. Each digest is its own transaction: the
message is appended to the mail sink, then the digest and what it carried are recorded. A crash in
between sends it again (at least once, never lost).

Mail goes to a sink, an mbox file (`--sink`, `WD_MAIL_SINK`), which the environment's mailer picks
up. Workdock does not talk to a mail server; in development and tests the sink is a file you read.

## Consequences

- A new command that changes something people care about gets notifications by being recorded:
  add a rule in `notify.ts` for its entity, not a call in its handler.
- A change made outside the app (SQL, a data migration, the directory sync) is not in the activity
  log and tells nobody. A data migration that should tell people writes its rows itself.
- Followers run inside the change: a slow rule slows every recorded change. Rules read through the
  repositories with indexes behind them; the heavy work (composing and sending mail) is the worker's.
- `notification_outbox` grows with use. Rows older than the digest window that were read or mailed
  can be pruned; nothing reads them but the Inbox's "All" tab.
