# Templates

A template is a saved list of tasks, each with the labels it gets and whether it is assigned to the
person using the template. Teams keep one for each kind of project they run again and again (a
launch, an onboarding, a quarterly review) and start the project from it, or add its tasks to a
project that is already running. Design: `docs/adr/0011-comments-and-templates.md`.

## Using a template

- **New project from template** (`templates.apply`): makes an active project with the name and key
  you give, then the template's tasks in order. The key follows the projects rule (a capital letter,
  then one to nine capitals or digits) and must be free: a key an archived project has is taken too.
  A taken key is refused with `400 invalid`, `field: key`, `reason: taken`, and a free `suggestion`.
- **Add template tasks to project** (`templates.add`): makes the template's tasks in an active
  project, after the ones it has.

Either way each task is made by `core.task.create` and each label attached by `labels.attach`, run
as steps of the templates command (`ext.run`, `docs/runbooks/new-extension.md`). So a task from a
template is made exactly as one from the palette is: the same checks, the activity log records it
with the templates command as `via`, and the person using the template is its actor. A label the
workspace does not have is made with `labels.create`.

Labels are extras: a label step that is refused, for example because the workspace has switched the
labels extension off, leaves that task without the label and the rest goes on (`ext.attempt`). A
task that cannot be made fails the whole command, and nothing it made is kept.

A task marked `assignToRunner` (`@me` in the line form) is assigned to whoever uses the template.
Each use counts: the Templates page shows how often and when a template was last used.

## Making and changing templates

| Command | What it does |
|---|---|
| `templates.save` ("New template") | A template from a name, an optional description and suggested key, and 1-100 tasks |
| `templates.capture` ("Save project as template") | A template from a project's open tasks (`includeDone` for all), their titles and label names |
| `templates.update` ("Rename template" in the palette) | Changes the name, description, suggested key or the whole task list |
| `templates.import` ("Import template") | A template from a template file (below); a name the workspace has gets " (imported)" |
| `templates.delete` | Deletes a template; projects made from it are not touched |

Template names are unique in a workspace, without regard to case (`400 invalid`, `field: name`,
`reason: taken`). Titles have their white space collapsed; label names are stored trimmed and lower
case, as labels are, at most ten per task.

Templates belong to the workspace: anyone with `templates.manage` (owners, admins and members) may
change or delete any of them, as with labels. Using one takes what its result takes: `projects.create`
for a new project, `tasks.write` to fill an existing one.

### Template files

A template travels between workspaces as a file: "Export <name>" on the Templates page downloads
`<name>.template.json`, and "Import a template file" (or "Import template" in the palette, with the
file's text pasted) makes a template from one. The file holds the template's content only:

```json
{
  "format": "workdock.project-template",
  "version": 1,
  "name": "Launch",
  "description": "What every launch needs",
  "suggestedKey": "LAUNCH",
  "tasks": [{ "title": "Write the launch post", "labels": ["marketing"], "assignToRunner": false }]
}
```

No ids, people or use counts: labels are names, found or made where the template is used. A file of
another `format` or `version` is refused (`400 invalid`) rather than read as a guess.

### The line form

The Templates page edits a template's tasks as text, one task per line
(`packages/shared/src/templateText.ts`):

```
Write the launch post #marketing #copy
Book the venue @me
// a line starting with // is a note, not a task
Check the budget with finance #finance @me
```

`#name` adds a label (no spaces in the line form), `@me` assigns the task to the person using the
template, and empty lines are skipped. The palette's "New template" takes the same form on one line,
with tasks separated by `;`.

## The API

Commands answer with the template, except `templates.apply` and `templates.add`, which answer with
the project as it is afterwards, and `templates.delete` (`{"deleted": true}`).

| Route | Answer |
|---|---|
| `GET /api/w/:ws/ext/templates/` | The workspace's templates, by name |
| `GET /api/w/:ws/ext/templates/:templateId` | One template |
| `GET /api/w/:ws/ext/templates/:templateId/export` | The template's file, as a download |
| `GET /api/w/:ws/ext/templates/suggested-key?name=...&templateId=...` | `{"key": ...}`: a free key for a new project of that name; the template's suggested key when it is free |

Data lives in `project_templates` and `project_template_tasks`
(`db/migrations/0014_project_templates.sql`), reached through `ctx.data.templates`. The empty
project itself is made by `ctx.data.templates.createProject`; there is no command that makes an
empty project.

## Switched off

When a workspace switches the extension off, the Templates page and its link, and the commands, go,
and the routes answer `403 extension_disabled`. The templates are kept and are there again when it
is switched back on. Projects made from templates are ordinary projects and stay as they are.
