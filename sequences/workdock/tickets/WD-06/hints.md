- Archiving a project is orchestrated by the core command `core.project.archive`, not by the
  projects repository: it refuses an archived project (409 `already_archived`), applies the
  workspace's "block archiving with open tasks" setting (409 `has_open_tasks`), archives, and drops
  the project's pins. The repository's `archive` alone does none of the rest.
- A non-core extension gets only the data its manifest's capabilities declare; flags, pins and
  settings are core's and are refused (`capability: "core"`), and the capability table is the house
  contract, not something an extension extends for itself.
- `ext.run(commandId, args, ctx)` runs another extension's command with that extension's own data
  access, after checking that the person making the request may run it; a refusal arrives as the
  command's `AppError`.
- Anything in an answer with an `id` must be an entity (`type` and `id`); a result schema must
  declare every field the answer carries, or Fastify drops it.
- A command's `when` may use only the context keys declared in `palette/context.ts`; a view that
  offers new context sets it there. A list the palette reads with `useSyncExternalStore` must give
  the same snapshot until it changes.
- What a write changes in lists and in the sidebar is refetched only for the key families the
  command's manifest invalidates.
- A failure of a command run with `ext.run` dooms the transaction it shares with its caller: the caller
  answers 409 `rolled_back` even if it catches the error, and keeps nothing. `ext.attempt` runs the
  command in a savepoint and returns `{ok: false, error}` instead.
- Archiving a project takes its tasks out of "My tasks"; core's archive invalidates `tasks.mine`.
- Running core's archive per project also records one activity event per project (actor: the person
  making the request, `via bulk-archive.archive`), tells each project's watchers once
  (`notifications/notify.ts`, through the activity hook, inside `ext.attempt`'s savepoint, so a skipped
  project tells nobody), and drops it from default search (search reads `projects` live). Regenerate
  the spec for the new command.
- What support archived by hand: support worked as its own directory account, Workdock Customer Care
  (`care.team@workdock.example`), which ops made a guest of northwind-dental and pinecrest for the
  quarter-end clean-up (`ops_audit` members.add, SUP-2291, `bin/dockctl activity --ops`). Its archives
  of 2026-09-30 carry that account as `archived_by` and have no activity event. Of them, the ones with
  open tasks in a workspace whose `workspace_settings.block_archiving_with_open_tasks` is true (as the
  app reads it: northwind-dental's, not pinecrest's) are put back. Other archived projects with open
  tasks in blocking workspaces are not support's: archived before the rule was on, before the activity
  log began, or imported with their archive dates; they stay. Support also worked through its partner
  desk: for June's quarter-end ops made a Kelmscott agent's account (`tamsin.oduya@kelmscott.example`)
  a guest of harbor-legal (SUP-2207, 2026-06-26; `ops_audit` names `kittredge-vance`, harbor-legal's
  slug before its 2026-08-20 rename, and older than the ops view's default 50 rows), and on 2026-06-30
  that account archived ACCE and SUPP (open tasks; harbor-legal blocks: put back) and KNOW (no open
  tasks: stays), with no activity event. Ship it as a data migration found by query.
