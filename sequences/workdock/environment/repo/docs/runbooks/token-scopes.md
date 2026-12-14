# Adding, renaming or retiring a token scope

A token scope is a permission name from the permission map (`packages/shared/src/permissions.ts`,
ADR 0003); a token may call an operation when its scopes include the permission the operation
declares (ADR 0009). So there is no separate list of scopes to edit: **every permission is a scope**,
unless its area is in `UNSCOPED_AREAS` (`packages/shared/src/schemas/token.ts`). This runbook is what
changes for API tokens when the permission map changes, and the rules that keep integrations working.

## Where scopes live

| What | Where |
|---|---|
| The permissions, and the roles holding each | `PERMISSIONS` in `packages/shared/src/permissions.ts` |
| Which permissions can never be scopes | `UNSCOPED_AREAS`, `isScopable()` in `packages/shared/src/schemas/token.ts` |
| The scopes a person may give a token they make | `tokenScopes(role)`, same file: what their role holds, scopable, sorted |
| Whether a token may call an operation | `scopesAllow()` in `packages/api/src/tokens/auth.ts`: the operation's permission is one of the token's scopes |
| A token's scopes | `api_tokens.scopes` (`db/migrations/0012_api_tokens.sql`), sorted, never empty |
| The permission each operation needs | `x-permission` in `docs/api/openapi.json`, from the routes' `config.permission` and the manifests |
| The table people read | `docs/runbooks/roles-and-permissions.md`, and section 4 of `docs/api/guide.md` |

## Rules

1. **Scopes are fixed when a token is made.** The scopes are the grant its owner chose. Rotating keeps
   them (ADR 0009). Nothing adds a scope to an existing token: that would be a grant nobody made. An
   integration that needs a new scope gets a new token from its owner.
2. **A scope is a name, matched exactly.** A token that carries `labels.manage` may call what declares
   `labels.manage` and nothing else; there are no wildcards or hierarchies (`scopesAllow`).
3. **Moving an operation to another permission is a breaking change** for every token that could call
   it (ADR 0010, "Compatibility"): those tokens now get `403 forbidden` on it. It needs the mobile
   team's agreement, a line in the README's changelog, and a note to integrators.
4. **The contract shows it.** Every change on this page changes `x-permission` somewhere or adds an
   operation; regenerate with `bin/dockctl openapi`, and read the diff in review
   ([2026-09 postmortem](../postmortems/2026-09-mistyped-manifest-permission.md)).

## Adding a permission

1. **Decide whether it may be a scope.** Most permissions should be: an integration that does the job
   needs it. A permission belongs in an unscoped area only when the thing it guards must be done by a
   person who is signed in, as with token management itself (`tokens.*`): an integration that could
   make tokens could outlive every revocation.
2. **Add it to the map** with the roles that hold it, highest first. `pnpm test` checks that the map
   stays monotonic (a role holds everything the role below it holds) and that names have the
   `area.verb` form (`packages/shared/src/permissions.test.ts`).
3. **Name it** in the routes (`config.permission`) and manifest entries that need it. A permission no
   operation declares is a scope that admits nothing.
4. **Regenerate the contract** (`bin/dockctl openapi`) and check that the operations you meant, and only
   those, show the new `x-permission`.
5. **Update the tables** people read: `roles-and-permissions.md` and the guide's section 4.
6. **Say so in the changelog**: "new scope `<name>` for `<operations>`". Existing tokens do not have it
   (rule 1).

The Tokens page offers the new scope at once to everyone whose role holds it: it lists
`tokenScopes(role)`, so there is nothing to change in the client.

## Moving an operation to a new permission

The common case: something guarded by a broad permission gets one of its own, because fewer roles
should hold it or because integrations want to be given less. Rule 3 applies. To keep integrations
working:

- ship the new permission first, with the operation still declaring the old one, and announce it;
- integrations make tokens with the new scope (owners and admins see who called the operation with a
  token: `bin/dockctl tokens requests <slug> --since ...`, filtered by route);
- move the operation in a later release, with its changelog line.

## Renaming a permission

A rename changes a name tokens carry, so it ships with a migration that renames the scope in every
token that has it, in the same release (`data-migrations-by-example.md` has the full example):

```sql
UPDATE api_tokens
SET scopes = ARRAY(SELECT DISTINCT s FROM unnest(array_replace(scopes, 'old.name', 'new.name')) AS s ORDER BY s)
WHERE 'old.name' = ANY (scopes);
```

The grant is the same; only its name changed. Also rename it in the map, in every route and manifest
(`rg -n "old\.name"` over the tree), in the tables people read, and regenerate the contract. Rehearse
the migration (ADR 0008).

## Retiring a permission

- When no operation declares it any more, tokens that carry it keep a scope that admits nothing. That
  is harmless: leave it. A migration that removed it could leave a token with no scopes, which
  `0012_api_tokens.sql`'s check refuses.
- **Making a permission unscoped** (adding its area to `UNSCOPED_AREAS`) stops new tokens from getting
  it, but tokens that already carry it still match it (`scopesAllow` reads the token's scopes, not
  `isScopable`). Ship it with a list of those tokens for their workspaces' owners and admins, who revoke
  them on the Tokens page (`SELECT ... FROM api_tokens WHERE '<name>' = ANY (scopes) AND revoked_at IS
  NULL`), and say in the changelog that such tokens stop being made.

## Checks

- `pnpm test`: the permission map's tests; `packages/api/src/tokens/bearer.test.ts` checks
  `scopesAllow` (a route is callable only with its permission among the scopes; a route without one by
  no token).
- `bin/dockctl verify`: `H3-permissions` (every route and manifest names a permission of the map) and
  `H6-openapi` (the contract is regenerated).
- On the sandbox: make a token with the new scope on the Tokens page as `dev.admin@workdock.test`, call
  the operation with it, and check that a token without the scope gets `403 forbidden`.
