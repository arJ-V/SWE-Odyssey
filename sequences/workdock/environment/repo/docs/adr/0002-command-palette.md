# ADR 0002: Palette commands are registered on both sides under their manifest ids

Status: accepted

## Decision

- A command is declared once, in its extension's manifest: id, title, permission, the cache
  families it invalidates (ADR 0004), an optional `when` and where it runs (`runs`: `server`, the
  default, or `client`).
- A server command is registered with `ext.command(id, { args, result }, handler)` in the
  extension's `server.ts`. Both schemas are required. The host registers
  `POST /api/w/:ws/cmd/<id>` for it and puts it in its dispatch table, the table `ext.run` uses
  too.
- Every command, server or client, is registered with `palette.register(id, { run })` in the
  extension's client file; `run` gets a run context (`c.server(args)`, `c.prompt`, `c.toast`, ...).
- `when` decides whether the palette offers a command in the current view. It may use only the
  context keys declared in `packages/client/src/palette/context.ts`.
- Nothing registers an id no manifest declares.

## Consequences

Rules `H2-commands` and `H2-when` in `dockctl verify`.
