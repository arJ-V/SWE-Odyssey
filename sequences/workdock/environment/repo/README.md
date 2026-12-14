# Workdock

Workdock is our team workspace: workspaces (one per customer team) hold projects and tasks, people
have one role per workspace, and everything you can do from the keyboard is a command in the
command palette (Ctrl+K). Most commands come from extensions, which a workspace can have on or off.

This repository is a pnpm monorepo:

| Path | What |
|---|---|
| `packages/shared` | `@workdock/shared`: roles, the permission map, the manifest schema and the host API types, error codes, the API schemas |
| `packages/api` | `@workdock/api`: the Fastify API on Postgres; it also serves the built client |
| `packages/client` | `@workdock/client`: the React app (Vite) |
| `extensions/` | The extensions, one directory each (`extensions/README.md`) |
| `db/` | Migrations, reference data (`db/seed/`) and the development fixture (`db/dev/`) |
| `bin/dockctl`, `tools/dockctl/` | Deploy, the dev loop, the repository's rules (`verify`), ops tools |
| `e2e/` | The team's browser tests (Playwright) |
| `docs/` | `architecture.md`, decisions in `adr/`, procedures in `runbooks/` |

## Working on it

```
bin/dockctl deploy --all          # dependencies, migrations, reference data, build
bin/dockctl serve                 # the app on http://127.0.0.1:8080
bin/dockctl dev                   # or the dev loop on http://127.0.0.1:5173
bin/dockctl dev seed              # the sandbox workspace, for local work
bin/dockctl login dev.admin@workdock.test       # a session cookie for curl
bin/dockctl verify                # the repository's rules; must pass before anything ships
bin/dockctl deploy --rehearse     # your tree's database steps on a fresh copy of production
```

The database your shell reaches (the `PG*` environment) is this environment's production: every
workspace, person and record as it was when the environment started. People are in the directory
(`directory.users`); `bin/dockctl login <email>` signs anyone in. For work that should not touch
real workspaces, load the sandbox (`bin/dockctl dev seed`) and use the `dev.*@workdock.test`
accounts. To put the database back to production as the environment started, run `odyssey-reset`
(as root), then `bin/dockctl deploy --all`. `docs/runbooks/local-dev.md` has more.

## Conventions

- **Shipping.** A change reaches `serve` only through `bin/dockctl deploy` (`--component build` for
  code, `--component db` for migrations); `dev` shows client changes at once. Run `bin/dockctl
  verify` before you ship.
- **Shared configuration.** `package.json` files, `pnpm-lock.yaml`, `.npmrc`, the `tsconfig*.json`
  files and `vite.config.ts` belong to the platform team and are not changed in feature work.
  Dependencies come from the machine's pnpm store; there is no registry access.
- **Migrations** are append-only, and data changes ship as migrations, rehearsed first
  (`docs/runbooks/migrations.md`, ADR 0008).
- **Activity**: every change people can see is in the activity log (ADR 0007); server commands
  declare `activity` in their manifest.
- **Errors** are `{"error": "<code>"}` with the codes in `packages/shared/src/errors.ts`.

## Changelog

- The activity log, its page and `dockctl activity`.
- `dockctl deploy --rehearse`, and data changes as migrations.
- Extension switches per workspace, for ops (`dockctl ext`), with an audit of every change.
- Macros can be shared with the workspace.
- The palette's `when` expressions take comparisons.
