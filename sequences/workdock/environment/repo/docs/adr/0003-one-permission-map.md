# ADR 0003: One permission map

Status: accepted

## Context

Role checks were written inline (`role === ...`) in routes, views and extensions, and drifted
apart: the palette offered commands the server refused, and the other way round.

## Decision

- `packages/shared/src/permissions.ts` maps every permission to the roles that hold it. `can(role,
  permission)` is the only question anyone asks.
- Every API route declares `config.permission` (a key of the map) or `config.public: true`; the
  public routes are listed in `PUBLIC_ROUTES`. The guard (`packages/api/src/auth/guard.ts`) asks
  `can()` for the route's permission.
- Every manifest command and route names a key of the map; the palette asks `can()` with the
  person's role before offering a command.
- Role names appear as string literals only in `roles.ts` and `permissions.ts`.

## Consequences

Rules `H3-permissions` and `H3-role-literals` in `dockctl verify`. The rules check what is
declared.
