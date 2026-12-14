- Every API entity carries a `type` string literal and an `id`. The client cache stores entities
  by `type:id`; an object a write appends to a list without a `type` is kept as a separate local
  row, and nothing replaces it later, so a refetched copy of the same task shows beside it.
- What leaves the server is decided by the route's response schema, not by what the handler
  returns: Fastify serializes with the schema and drops every property it does not declare. A
  handler that sets `type` on an object whose schema has no `type` sends no `type`.
- The task create and update routes still answer with an older response schema of their own
  (`routes/schemas.legacy.ts`); the entity schemas live in the shared package.
- Commands declare a `result` schema in `ext.command(id, { args, result }, handler)`, serialized the
  same way; `labels.create` has one of its own.
- The entity-shape rule of `dockctl verify` reads only `GET` routes today. Rules read source as
  data with the TypeScript compiler API; the rule already has a helper that reads a TypeBox
  schema into a shape.
- The public API's contract `docs/api/openapi.json` is generated (`bin/dockctl openapi`) and checked by
  `H6-openapi`: a change to a route's response schema needs the spec regenerated. The board and the
  task drawer (`views/tasks/writes.ts`) change tasks through the same PATCH and take its answer into
  the cache, so they show the fix too.
