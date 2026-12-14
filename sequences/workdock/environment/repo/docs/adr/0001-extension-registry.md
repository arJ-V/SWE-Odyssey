# ADR 0001: Extensions are declared by manifests and loaded from generated registries

Status: accepted

## Context

Extensions used to be imported by hand in the API and the client. Two of them shipped with a
command the other side did not know, and one imported the database driver directly.

## Decision

- Every extension is a directory `extensions/<id>/` with a `manifest.json` valid against
  `packages/shared/src/manifest.ts`: its `id` (the directory name), `name`, `version`, the
  `commands` it adds (ids prefixed `<id>.`) and the `routes` it serves (under
  `/api/w/:ws/ext/<id>/`).
- The API and the client never import an extension. `bin/dockctl gen` writes
  `packages/api/src/extensions/registry.gen.ts` and `packages/client/src/extensions/registry.gen.ts`
  from the manifests (each manifest verbatim, the modules by id); both files are committed and the
  gate checks that they match.
- Extension code imports only `@workdock/shared`, `react` (client files) and files in its own
  directory. Data comes through `ctx.data`, never from a driver.
- `core` is built in (`"builtIn": true`): it registers in the API's main scope, beside the core
  routes, and cannot be switched off. Every other extension is registered inside a Fastify scope of
  its own, `extensionScope`, so a misbehaving extension's hooks and decorators cannot reach core
  routes.

## Consequences

Adding an extension is a directory and `dockctl gen`. Rules `H1-manifest`, `H1-generated` and
`H1-imports` in `dockctl verify`.
