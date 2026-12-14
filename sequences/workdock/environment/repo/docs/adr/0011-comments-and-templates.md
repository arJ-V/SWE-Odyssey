# ADR 0011: Comments and templates are extensions with data of their own

Status: accepted

## Context

Two things people asked for kept coming back in every customer call:

- **Discussion next to the work.** Decisions about a task were made in chat threads and email, and
  lost there. Support saw the pattern from the other side: "who decided this task was done?" had no
  answer in Workdock. People wanted to comment on a task, point a colleague at it with an
  `@mention`, and find the thread later from the task.
- **Repeatable projects.** Teams that run the same kind of project every quarter (a launch, an
  onboarding, a review) rebuilt it by hand each time, or kept a "template project" around that
  someone eventually archived or filled with real work. Macros (`extensions/macros/`) were stretched
  to cover it: a shared macro of twenty `core.task.create` steps, with project ids baked into its
  arguments, that only worked in the project it was recorded against.

Both are optional for a workspace, like CSV export or macros, so both belong in extensions
(ADR 0001). But every extension so far either works on core's data (labels, standup, export-csv) or
keeps a little of its own that the data API already had (macros). Comments and templates each need
tables nobody else has, and that raised the question of where their data access lives.

## Decision

### Data an extension owns

- **An extension's own tables get a repository and an area of the data API**, as core's tables do:
  `packages/api/src/repos/comments.ts` owns `comments`, `comment_mentions` and `comment_reactions`;
  `repos/templates.ts` owns `project_templates` and `project_template_tasks` (the ownership rule,
  ADR 0005). Extension code reaches them as `ctx.data.comments` and `ctx.data.templates`
  (`packages/api/src/extensions/context.ts`, declared in `DataApi` in
  `packages/shared/src/manifest.ts`), never through a driver (ADR 0001).
- The migrations are base migrations like any other (`db/migrations/0013_comments.sql`,
  `0014_project_templates.sql`). Switching an extension off in a workspace hides it there and keeps
  its rows: switched back on, every thread and template is where it was.
- Entities have their own shared schemas (`packages/shared/src/schemas/comment.ts`,
  `template.ts`) with `type` and `id` (ADR 0004, ADR 0006), so the client's cache keeps one copy of a
  comment whether it came from a thread, a mention list or a command's answer.

### Comments

- A comment belongs to one task and records its project, so a project's counts are read without the
  task table. Anyone who can see a project reads its threads; writing takes the new permission
  `comments.write` (every role: guests are often the people with the question). People change and
  delete their own comments; deleting someone else's takes `comments.moderate`. Nobody edits someone
  else's words.
- **Mentions are handles**: `@` and the local part of a member's email. The server works them out
  from the text when it is saved (`extensions/comments/mentions.ts`) and stores who was mentioned,
  so a thread shows people under their current names and "Mentioned you" is a query, not a search.
  The client and the server read text with the same code (`packages/shared/src/commentText.ts`): a
  mention the server stored is the one the reader sees. The text is never HTML.
- **Deleting keeps the place.** A deleted comment stays in its thread without its text, mentions
  or reactions, with who deleted it and when; a conversation with a hole in it still reads in order.
- Archived projects keep their threads read-only (deletion aside), like their tasks.
- Every comment command records activity (ADR 0007): a comment is a change others see.

### Templates

- A template is the workspace's: a name, a description, the key to offer for a new project, and an
  ordered list of tasks with label names and whether each goes to the person using it. Anyone with
  the new permission `templates.manage` may change any template, as anyone with `labels.manage` may
  change any label.
- **Using a template runs core's commands.** The tasks are made by `core.task.create` and labelled
  by `labels.attach` (and `labels.create` for a label the workspace lacks), run with `ext.run` as
  steps of `templates.apply` or `templates.add`. So a task from a template is made exactly as one
  from the palette: the same checks, the activity log's event for each step with the templates
  command as `via` and the person using the template as the actor, and one transaction for the
  whole template. This is the rule standup already follows; templates is the second extension to
  depend on it, with more than one target.
- **Labels are extras.** A label step runs with `ext.attempt`: when it is refused, the task stays
  without that label and the template goes on. A task that cannot be made fails the command and
  nothing the template made is kept.
- **The empty project is made by the templates area** (`ctx.data.templates.createProject`), not by a
  command: Workdock has no "new empty project" command, and a template is the only way the app
  makes projects. Making a project takes the new permission `projects.create`; filling an existing
  one takes `tasks.write`. If a plain "New project" command arrives, templates should run it with
  `ext.run` like the tasks.
- Templates travel between workspaces as files (`workdock.project-template`, version 1): content
  only, labels by name, never ids, people or counts.

## Consequences

- Two more extensions, eleven more commands and seven more routes, all in the API contract
  (`docs/api/openapi.json`, ADR 0010): a change to the data API, to `ext.run` or to how a command is
  authorized has two more callers to keep working, and `templates.apply` runs three other commands.
- Four new permissions in the map (`comments.write`, `comments.moderate`, `templates.manage`,
  `projects.create`), each available as a token scope (ADR 0009).
- The client shows an extension's views only while it is on in the workspace (the "Discussion of
  <task>" button and panel, "Mentioned you" on My tasks, the Templates page and its link), asking
  `packages/client/src/extensions/enabled.ts` as the palette asks for commands.
- Neither extension writes the activity log itself or reads another extension's tables; anything that
  wants a comment or a template goes through `ctx.data` or the extension's routes.
- The extensions' READMEs (`extensions/comments/README.md`, `extensions/templates/README.md`) are
  the user-facing reference; this record is why they look the way they do.
