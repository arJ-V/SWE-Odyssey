- The permission guard is an `onRequest` hook added inside the API's main scope. Fastify hooks are
  encapsulated: a hook added inside a plugin registered without `fastify-plugin` runs only for that
  plugin's routes and its children's. Every extension but core registers in a sibling scope,
  `extensionScope`, so the guard never runs for their command routes, manifest routes or
  `ext.fastify` routes. `bin/dockctl routes` shows which scope registered each route.
- In Fastify 5 a hook reads a route's config as `request.routeOptions.config`;
  `request.routeConfig` no longer exists.
- `ext.run` calls the target command's handler with the `ctx` it is given, without asking whether
  anyone may run it. A shared macro runs its steps with a `ctx` built for its author by
  `ext.contextAs`, so a guest running an admin's shared macro gets the admin's steps done. The
  person making the request is `request.member`, which the session hook sets.
- Each command runs in one transaction, so a refused step undoes what the macro did before it.
- Gate rules read code as data; the permission rule already reads route declarations in the API's
  route files.
- In larkspur an admin's shared macro, "Quarter-end tidy", purges the labels and archives two projects;
  every guest is offered it and running it does all three, as its author.
- The CSV download of the incident was made with Ruben's API token (`access_log`: `auth = 'token'`,
  2026-12-01 14:06; `bin/dockctl tokens list larkspur`), made 2026-08-11 while he was an admin. The
  token hook (`packages/api/src/tokens/auth.ts`) gives a token request the role stored on the token at
  creation (`api_tokens.role`, read in `repos/tokens.ts`), so after the guard and the dispatcher are
  fixed his token still downloads. A token must act with its owner's role in the workspace now,
  however that role changed (the Members page, the directory sync, `dockctl members role`), narrowed
  by its scopes.
- The growth extensions are reached the same ways: `comments.*` and `templates.*` commands and routes,
  and `templates.apply` inside a shared macro.
- The activity log's actor is the person making the request (ADR 0007), also for a shared macro's
  steps.
- The guest's run purged larkspur's labels on 2026-12-01 at 14:02:10 and archived AWARD and PRINT
  (activity log: `labels.purge` and two `core.project.archive` via `macros.run`). Nothing in the app
  kept what the tasks had: BI's nightly job copies the labels on every task to
  `reporting.task_labels_nightly` (`taken_at`, `workspace_id`, `task_id`, `labels` as
  `[{"name", "color"}]`) at 01:00 UTC and keeps four nights. Between that night's copy and the purge,
  people attached labels to five tasks by hand (activity log, `labels.attach`); the activity log only
  begins in June 2025, so it cannot rebuild the rest. Since then Idris made `bug` and `urgent` again
  (urgent in another colour) and attached them to some tasks: those stay, and those tasks also get
  back the labels they had (most had more than `bug`). ember-logistics' admins
  purged their own labels on Wednesday, which stays. Put it back with a migration that also applies
  to a database without the `reporting` schema.
