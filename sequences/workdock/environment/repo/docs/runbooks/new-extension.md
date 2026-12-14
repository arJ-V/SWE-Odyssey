# Extensions

- An extension is a directory `extensions/<id>/` with `manifest.json`, `server.ts` and `client.ts`
  (ADR 0001); `extensions/standup/` is a small one.
- Its manifest declares every command and route it serves, each with a permission from
  `packages/shared/src/permissions.ts`, and each command with the cache families it invalidates.
- The generated registries follow the manifests (`bin/dockctl gen`), `bin/dockctl verify` passes,
  and the app sees a change only after a build.

## The server side

`server.ts` exports `register(ext)`; the host calls it once at start. The host API (types in
`packages/shared/src/manifest.ts`):

```ts
ext.command(id, { args: <TypeBox schema>, result: <TypeBox schema> }, async (ctx, args) => result)
ext.route(method, path, async (ctx, request, reply) => body)   // declared in manifest "routes"
ext.fastify                                                      // the raw scoped instance, for streaming
ext.contextFor(request)                                          // ctx for raw routes
ext.run(commandId, args, ctx)                                    // run another command as part of this one, with this ctx
ext.attempt(commandId, args, ctx)                                // the same; a failure comes back as { ok: false, error }
ext.contextAs(userId)                                            // a ctx for another member of the workspace (macros only)
ctx = { workspace, member: { userId, role }, data: { projects, tasks, labels, members, macros, flags } }
```

- `ext.command` registers `POST /api/w/:ws/cmd/<id>` (body `{"args": {...}}`, checked against
  `args`; the answer is serialized with `result`) and adds the command to the host's dispatch
  table. The handler runs in one transaction.
- `ext.route` serves a route the manifest declares, with the route's permission.
- `ext.fastify` is the extension's Fastify scope, for routes that stream (see `export-csv`).
  Declare such a route in the manifest too, and get its `ctx` with `ext.contextFor(request)`.
- `ext.run` runs another command, from any extension, as part of the caller's command: it looks
  the command up in the dispatch table and calls its handler with the `ctx` you pass. The caller's
  command was already authorized, so `ext.run` does not check again. `standup` uses it to create
  its task with `core.task.create`. The command it runs shares the caller's transaction (`run` and
  `attempt` in `packages/shared/src/manifest.ts` say what a failure does to it).
- `ctx.data` is the data API, bound to the request's workspace and member. Throw
  `AppError(code, status)` from `@workdock/shared` to refuse.

## The client side

`client.ts` exports `activate(palette)` and calls `palette.register(id, { run })` for every
command of the manifest (`docs/runbooks/new-command.md`).
