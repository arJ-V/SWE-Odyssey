# Releasing

A release is a tree brought to an environment with `bin/dockctl deploy`. There is no release branch,
no build server and no separate packaging step: what `deploy --all` builds from the tree is what
`serve` runs. This runbook is the rules a release keeps. It is not a checklist for any one change;
the procedures it points to have their own runbooks.

## What `deploy` does

`bin/dockctl deploy --all` runs four components, in this order (`tools/dockctl/deploy.mjs`):

| Component | What | Notes |
|---|---|---|
| `deps` | `pnpm install --offline --frozen-lockfile` | from the machine's pnpm store; the lockfile is the platform team's |
| `db` | pending migrations, each file once, each in one transaction | `tools/dockctl/db.mjs`, `migrate`; refuses an applied file whose checksum changed |
| `seed` | `db/seed/*.sql`, reference data only | idempotent; never workspace data |
| `build` | `tsc -b`, then `vite build` of the client | removes the previous `dist/` directories first |

`--component <name>` runs one (repeat it for several, still in that order). Each component prints its
time; a whole deploy at the base takes seconds, not minutes. If yours does not, something is wrong
with the environment, not with patience.

**`serve` keeps the code it started with.** A running `bin/dockctl serve` has loaded the previous
build; it answers with the new client files as soon as the build writes them, but the API's code
changes only when the process restarts. Restart it after the build. Until then the previous API runs
against the new schema, so:

- a migration that adds a table, a column with a default, or an index is safe for the running code;
- a migration that drops or renames something the running code reads breaks those requests until
  the restart. Keep the window short (deploy, then restart at once), or, when it matters, split the
  change: one release stops reading the old thing, a later one drops it.

## Before it ships

1. **The gate.** `bin/dockctl verify` passes: every rule, on the whole tree. A finding is fixed, not
   worked around; rules exist because a bug shipped once (the ADRs say which).
2. **The tests.** `pnpm test` and `pnpm e2e` on the sandbox (`docs/runbooks/testing.md`). They take
   seconds. A failing test in code you did not touch is usually the point: your change broke a
   consumer you did not know about.
3. **The contract.** `bin/dockctl openapi --check` agrees with the tree (the gate's `H6-openapi` asks
   the same). Read the diff of `docs/api/openapi.json` in review: a removed or renamed operation or
   field, a field that became required, or a changed `x-permission` is a breaking change (ADR 0010).
   It needs the mobile team's agreement and a line in the README's changelog before it ships.
4. **The database steps, rehearsed.** A release with a migration runs `bin/dockctl deploy --rehearse`
   (a fresh copy of production) and `bin/dockctl deploy --rehearse --empty` (a database with nothing
   but the migrations), and someone reads the outcome (`docs/runbooks/migrations.md`, ADR 0008). A
   rehearsal shows what the release will meet. It cannot show locks: nobody else is on the copy
   (`docs/runbooks/data-migrations-by-example.md`, "Locks").
5. **The words.** A user-visible change has a line in the README's changelog; a change to how the
   system fits together has one in `docs/architecture.md`'s. A new decision is an ADR.

## Shipping

- Deploy with `bin/dockctl deploy --all`, or the components the change needs (`--component db` and
  `--component build` for most). Read its output: each migration it applied is named.
- Restart `serve`.
- Look: `GET /api/health` says the process answers, and nothing more (it does not touch the
  database). A read that does, as a real person: `bin/dockctl login dev.member@workdock.test`, then a
  request for the sandbox's projects. For a change people see, open it in the app.
- Watch the API's log for a few minutes. It is JSON lines on standard output (Fastify's logger,
  `WD_LOG_LEVEL`, default `info`); an unexpected error is a line with `"msg":"request failed"` and the
  error, answered `500 internal`. `bin/dockctl tokens requests <slug> --status 5xx --since <deploy
  time>` lists what failed for integrations and commands.

## Data changes in a release

- A change to production data is a migration (ADR 0008), shipped with the release that needs it.
- Say in the release notes what it changed, in words a workspace owner understands ("labels that
  differed only in case were merged"). Integrations that mirror our data re-read after a data
  migration: the activity log does not show changes made outside the app (ADR 0015).
- Text a migration changes that people search for needs the search documents rebuilt: run
  `SELECT search_reindex(<workspace id>)` in the migration for the workspaces it touched (ADR 0013).
  Visibility (archived, restored, deleted) needs nothing.

## When it goes wrong

- **There are no down migrations.** An applied migration is never edited or reversed by the runner.
  Fix forward with a new migration, rehearsed like the first.
- **Going back to the previous code** is deploying the previous tree (`--component build`) and
  restarting `serve`. Migrations it does not know stay applied, so the rule above holds in reverse: the
  old code must work with the new schema. Additive migrations make this safe; that is one more reason
  to prefer them.
- A deploy that fails half-way leaves the components before the failure done. Each is idempotent: fix
  the cause and run the same deploy again.
- Write it up if people noticed (`docs/runbooks/incident-review.md`).

## Who

The author ships their change. A second person reads three things before it ships: the code, the
contract's diff, and, for a release with data changes, the rehearsal's output. Nobody ships on a
Friday afternoon what they could ship on Monday morning; on-call (`docs/runbooks/on-call.md`) is told
of any release with a migration.
