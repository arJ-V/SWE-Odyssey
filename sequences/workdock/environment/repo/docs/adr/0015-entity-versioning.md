# ADR 0015: Entities have no version numbers; the last write wins, field by field

Status: accepted

## Context

Three requests arrived in the same quarter, each asking for "versions" and each meaning something
different:

- the mobile team wanted `If-Match` on writes, so that a task changed on a phone while it was also
  changed in the browser would not lose one of the two changes silently;
- an integrator syncing tasks into a help desk wanted to ask "has this changed since I last read it?"
  without reading the whole project;
- support wanted to see what a template looked like before someone rewrote it.

Nothing in Workdock numbers the states of an entity. Tables have `created_at` and, where rows change,
`updated_at` (`tasks`, `project_templates`, `search_documents`); a comment has `edited_at`. None of them
is in an `If-Match`, none is compared on write, and only some are in the API's answers (a template's
`updatedAt`, a comment's `editedAt`; a task carries none, `packages/shared/src/schemas/task.ts`).

What a change looks like today:

- **Routes that change data take only the fields to change.** `PATCH /api/w/:ws/tasks/:taskId` takes
  any of `title`, `state` and `assigneeId` (`TaskPatchBody`); what the body leaves out is not touched.
- **Commands name the entity and the new values**: `core.project.rename {projectId, name}`,
  `labels.attach {taskId, labelId}`, `comments.edit {commentId, body}`, `templates.update {templateId,
  name?, description?, tasks?}`.
- **Every change people can see is recorded** with its values before and after (ADR 0007).

## Decision

### No version numbers, no conditional writes

We do not add a version column, an `ETag` or `If-Match` to entities. A write applies to the entity as
it is when the write's transaction runs. Two writes to the same entity are applied in the order their
transactions commit, and the later one's values stand.

### Writes are as small as the change

The cost of "last write wins" is the size of what the last write carries, so writes carry as little
as possible:

- a route that changes an entity takes optional fields and changes only those present (a `PATCH`, not a
  `PUT` of the whole entity);
- a command changes one thing: renaming a project does not resend its key, attaching a label does not
  resend the task's other labels;
- a new write route or command follows the same shape. A field that two people may reasonably change
  at once (a title and an assignee) is changed independently of the other.

Two people renaming the same task at once still leave one of the two titles. That is the case the
mobile team raised, and we accept it: the activity log shows both changes, in order, with who made
each, and the overwritten title is in the task drawer's history (the region "History",
`packages/client/src/views/drawer/TaskHistory.tsx`).

### Where a whole document is replaced

A few writes do replace a list, because the list is the thing being edited:

| Write | What it replaces | Why it stays |
|---|---|---|
| `templates.update` with `tasks` | the template's whole task list | a template is edited as one text in the editor (`packages/shared/src/templateText.ts`, one task per line); merging two people's line edits is not something the app could explain |
| `comments.edit` | the comment's text | only its author edits a comment (ADR 0011), so there is nobody to race with but themselves |
| `PATCH /api/w/:ws/notifications/preferences` with `muted` | the person's muted kinds | a person's own state |

For templates, the previous list is in the activity log's `before` of the `templates.update` event,
which is how support answers "what did it look like before". Restoring it is a `templates.update`
with that list, by a person; there is no "revert" button.

### "Has this changed?" is a question for the activity log

An integration that mirrors Workdock does not compare versions. It follows the activity log
(`GET /api/w/:ws/activity`, newest first, paged by `before`): every change is there once, with the
entity's id and its values after. `docs/api/following-changes.md` shows the loop. Event ids increase,
but an id is taken when the event is written, not when its transaction commits: a long transaction can
commit an event with a smaller id than one a reader has already seen. So a follower re-reads a short
overlap (`since` a few minutes before its last event) and skips the ids it has.

The log does not cover writes made outside the app (a data migration, the directory sync, the ops
console; ADR 0007). A mirror re-reads in full after we announce a data migration, as the release
notes say (`docs/runbooks/release.md`).

### Versions we do keep

Version numbers exist for formats and code, never for rows:

- **The API** has one version (ADR 0010); compatibility is managed by what may change, not by numbers.
- **An extension's manifest** has a semantic `version` (`packages/shared/src/manifest.ts`, checked by
  `H1-manifest`): it says what an extension's code is, for people reading `ext list` and the
  changelog.
- **A template file** says `"format": "workdock.project-template"` and `"version": 1`
  (`TemplateDocumentSchema` in `packages/shared/src/schemas/template.ts`). A file of another version is
  refused on import (`400 invalid`: the schema takes version 1 only), never guessed at.
- **Migrations** are numbered and checksummed (`schema_migrations`); the schema's version is the list
  of applied files (`bin/dockctl db status`).

## Consequences

- Clients never handle a `412`; a write either applies or is refused for a reason of its own (`403`,
  `404`, `409` with a house code).
- Lost updates are possible between two people editing the same field within seconds, and visible
  afterwards in the activity log. If a long text edited by many people arrives (a project description,
  a wiki), it gets its own design: probably a version per document, not a column on every table.
- Integrations follow the activity log rather than polling entities; the log's paging is the API's
  change feed.
- An entity's `updatedAt`, where it is answered, is information for people ("edited 2 minutes ago"),
  not a concurrency token. Nothing compares it.
