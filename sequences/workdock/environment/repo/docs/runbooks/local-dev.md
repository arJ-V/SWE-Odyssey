# Local development

```
bin/dockctl deploy --all        # first time, and after pulling
bin/dockctl dev                 # http://127.0.0.1:5173, the API on 8080
```

`dev` rebuilds the TypeScript projects on change and restarts the API; the client reloads through
Vite. To see what ships, build and serve: `bin/dockctl deploy --component build && bin/dockctl serve`
(http://127.0.0.1:8080). Client changes reach `serve` only after a build.

## The database

Your `PG*` environment points at this environment's database, `workdock`: production as it was when
the environment started (every workspace, its people and their history), upgraded by your deploys.
Treat it as production: a change you make by hand there is not a change anyone else will have.

- **The sandbox.** `bin/dockctl dev seed` loads a small workspace, `sandbox`, on the directory's
  development accounts: `dev.owner@`, `dev.admin@`, `dev.member@`, `dev.member2@` and `dev.guest@`
  (all `@workdock.test`). The e2e tests use it.
- **Trying a migration.** `bin/dockctl deploy --rehearse` applies your tree's migrations and reference
  data to `workdock_rehearse`, a fresh copy of production; `--rehearse --empty` to a database with no
  data at all. Your database is untouched (`docs/runbooks/migrations.md`).
- **Starting over.** `odyssey-reset` (as root) puts the environment's services, this database
  included, back to production as the environment started. Then redeploy: `bin/dockctl deploy --all`.

## Calling the API by hand

```
bin/dockctl serve &
cookie=$(bin/dockctl login dev.admin@workdock.test)
curl -s -H "cookie: $cookie" http://127.0.0.1:8080/api/w/sandbox/projects
curl -s -H "cookie: $cookie" -H 'content-type: application/json' \
     -d '{"args": {"name": "triage"}}' http://127.0.0.1:8080/api/w/sandbox/cmd/labels.create
```

The team's browser tests are in `e2e/` (`pnpm e2e` against a running `serve`, with the sandbox
loaded).

Other useful commands: `bin/dockctl routes` (the route table), `bin/dockctl db psql`,
`bin/dockctl verify --rule H4-fetch`, `bin/dockctl activity <slug> --since 2026-01-01`.
