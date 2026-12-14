# ADR 0010: The public API and its contract

Status: accepted

## Context

With API tokens (ADR 0009) the API stopped being the client's private business. The mobile app is
built by another team on another release train, and customers' integrations are built by people
we never meet. Until now they learnt the API by reading `packages/api/src/routes/` and the shared
schemas, or by watching the browser's network tab:

- a field renamed in a shared schema broke the mobile app's task list for a week, because nothing
  said the field was public;
- an integration posted to a command with the arguments of an older release and got `400 invalid`
  with no way to see what the command takes;
- two hand-written descriptions of the same endpoint (a wiki page and a support macro) disagreed
  with each other and with the code.

The schemas already exist: every route and every server command declares TypeBox schemas for what
it takes and answers (ADR 0006, ADR 0002), and the permission it needs (ADR 0003). What was missing
was one document, made from them, that cannot drift.

## Decision

### What is public

The public API is everything under `/api/` that the house declares:

- the core routes, `packages/api/src/routes/*.ts` and `packages/api/src/legacy/*.ts`;
- every server command of every extension: `POST /api/w/:ws/cmd/<command id>` with
  `{"args": {...}}`, answered with the command's result (ADR 0002);
- every route an extension's manifest declares (`routes` in `manifest.json`), such as the CSV
  downloads and the label list. Their answers are the extension's own and the contract does not
  describe them.

Routes an extension registers without declaring them in its manifest, and the client bundle, are
not part of it.

### The contract

- **`docs/api/openapi.json`** is the contract, an OpenAPI 3.1 document. It is written by
  **`bin/dockctl openapi`** (`tools/dockctl/openapi.mjs`) and never by hand.
- The generator **reads the source as data**, as the gate does: the route calls and their
  `schema` and `config`, the manifests, and the `ext.command(id, { args, result }, ...)` calls, with
  the TypeBox expressions they name evaluated from the source. Nothing is imported, built or run,
  so it works on a fresh checkout and in the gate.
- An object schema exported from `packages/shared/src/schemas/` is a **component**, named after the
  export without its `Schema` suffix (`TaskSchema` is `#/components/schemas/Task`). Other schemas
  are written where they are used.
- **Doc comments are documentation.** A `/** ... */` comment on such an export, or on a property of
  an object schema, is its `description` in the contract: write it for the API's users, and keep it
  true, because the gate holds it to the committed contract like any other change.
- Every operation carries its permission (`x-permission`, the scope a token needs); commands also
  carry their extension (`x-extension`) and whether the activity log records them (`x-activity`).
  The two credentials are the security schemes `session` (the `wd_session` cookie) and `token` (an
  API token as a bearer). Public routes have no security requirement.
- Errors are the house errors (ADR 0006): `{"error": "<code>"}` with the codes of
  `packages/shared/src/errors.ts`; the contract names them by status (`#/components/responses/...`).
- **Deterministic output**: keys sorted at every level, two-space indentation, a final newline, and
  no time, host name or file path. The same tree gives the same bytes, on any machine.

### Keeping it true

- **`H6-openapi`** in `bin/dockctl verify`: the committed `docs/api/openapi.json` must be exactly
  what `bin/dockctl openapi` writes from the tree. A change to a route, a command, a manifest or a
  shared schema ships with the regenerated contract, in the same change, so the review shows what
  the API's users will see. `bin/dockctl openapi --check` asks the same question on its own and
  lists each operation and schema that differs.
- Schemas are written so the generator can read them: `Type.*` calls, consts, imports, small
  helper functions whose body is one `return` (`Nullable`), and `.map` over a constant list
  (`RoleSchema`). Anything else is a finding at its file and line, not a silent gap in the contract.

### Compatibility

- **Additive changes are free**: a new route, a new command, a new optional argument or query
  parameter, a new field in an answer. Clients ignore fields they do not know.
- **Breaking changes** need the mobile team's agreement and a line in the README's changelog
  before they ship: removing or renaming a route, a command, an argument or an answer's field;
  making something optional required; narrowing what a field may hold; changing a permission so
  that someone who could call an operation no longer can. The contract's diff in review is where
  they are noticed.
- There is one version of the API. `/api/v1/settings` is the settings page's own store and is not a
  version of anything else.

## Consequences

- The mobile team generates its client types from `docs/api/openapi.json`; integrators read it and
  `docs/api/guide.md`.
- A change to an entity's schema or a route's answer is visible as a contract diff in review, and a
  forgotten regeneration fails the gate. Rule `H6-openapi`.
- The generator understands a fixed set of TypeBox constructs. A schema that needs another one
  extends `tools/dockctl/openapi.mjs` in the same change.
