# ADR 0004: A normalized client cache

Status: accepted

## Decision

- Every entity the API returns carries `type` (a string literal in its schema) and `id`. Anything
  with an `id` is an entity.
- The client store (`packages/client/src/cache/store.ts`) keeps each entity once, under `type:id`.
  When a response carries an entity, the cached copy is replaced, so every view that shows it
  follows a write at once.
- Normalization cannot tell that a list changed membership. Every write declares the key families
  it invalidates (`useMutation({ request, invalidates })` in views, `invalidates` in manifest
  commands); the store refetches the active queries of those families in the current workspace.
- Query keys are built from the families in `packages/client/src/cache/keys.ts`.
- Only `packages/client/src/api/http.ts` calls `fetch`.

## Consequences

Rules `H4-query-keys`, `H4-invalidates`, `H4-fetch` and `H4-entity-shape` in `dockctl verify`.
`H4-entity-shape` reads the response schemas of `GET` routes.
