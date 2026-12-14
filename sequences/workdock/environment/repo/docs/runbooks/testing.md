# Tests

Run them before you ship. They are fast, they need nothing but your stack, and most of what they
check is somebody else's code that your change can break.

```
bin/dockctl deploy --all      # the unit tests run on the build, the database tests on your server
pnpm test                     # every unit test: about 5 s
bin/dockctl dev seed && bin/dockctl serve &
pnpm e2e                      # the browser tests on the sandbox: about 15 s
```

`bin/dockctl verify` is a separate gate; the tests do not replace it, and it does not run them.

## What runs where

| Script | Files | Runs | Needs |
|---|---|---|---|
| `pnpm test:unit` | `packages/shared/src/**/*.test.ts`, `packages/api/src/**/*.test.ts` | the built output (`node --test` on `dist/`) | a build; the database server for the API's database tests |
| `pnpm test:client` | `packages/client/src/**/*.test.ts` | the source, through Node's type stripping (`tools/dockctl/test/client-imports.mjs`) | `node_modules` |
| `pnpm test:tools` | `tools/dockctl/test/*.test.mjs` | the gate's rules on `tools/dockctl/test/fixtures/`, the console, the spec generator | `node_modules` |
| `pnpm e2e` | `e2e/*.spec.ts` | Playwright against a running `serve` | the sandbox loaded |

`pnpm test` runs the first three in that order.

## Database tests

A test that needs Postgres makes its own database: `scratchDatabase("<name>")` in
`packages/api/src/db/scratch.ts` copies the environment's empty database (`workdock_empty`, what
`deploy --rehearse --empty` starts from), applies this tree's migrations and reference data with
`dockctl deploy --component db --component seed`, and drops it when the file is done
(`WD_TEST_KEEP=1` keeps it for a look with `PGDATABASE=workdock_test_<name> psql`). Your own
database is never used: the `PG*` settings give the server and the identity only. Each file has its
own database, so files run in parallel.

The fixtures (`workspace`, `member`, `project`, `task`) are rows as the app makes them; the code under
test then reads and writes through the repositories and a `TenantCtx`. People come from the
directory by position (`people(n)`), never by name.

## Writing a test

- **The house rules hold in tests.** `bin/dockctl verify` reads test files like any other source:
  no role literals (take them from `ROLES`: `const [OWNER, ADMIN, MEMBER, GUEST] = ROLES`), no
  `pg` or `.query` outside `repos/` and `db/`, and a test in `repos/` has an `// owns:` header and no
  SQL of its own (fixtures and raw checks belong to `db/scratch.ts`, or to a test beside the
  subsystem, as `notifications/notify.test.ts` does). The ownership rule reads any string there that
  starts like a statement as SQL, a test's title included ("update changes ..." names a table).
- **Test the contract, not the implementation.** A test reads what a module promises (its doc
  comment, the ADR, the UI contract) and fails when that changes; behaviour nothing promises is not
  pinned by a test.
- **Client tests import `.ts` modules only.** Node does not compile JSX; logic a test needs lives in a
  `.ts` beside its view (`views/board/columns.ts` beside `BoardView.tsx`). Start the file with
  `/// <reference types="node" />`.
- **Browser tests make what they change.** The sandbox is shared and kept between runs: a spec that
  changes something works on a project of its own (`fresh(api, name, titles)` in `e2e/fixtures.ts`,
  archived again afterwards), with unique names. Read-only specs may use the sandbox's own projects.
  Use the UI contract's names (`docs/architecture.md`).
- **A new gate rule gets a fixture case** in `tools/dockctl/test/gate.test.mjs`: the clean tree passes,
  one change makes the rule, and only it, name the file.
