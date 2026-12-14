# workdock fact probes: results

Run 2026-12-05 on `odyssey-build-3` (Ubuntu 24.04, kernel 7.0, Docker 29, x86_64, 32 CPUs,
`kernel.apparmor_restrict_unprivileged_userns = 0`), in workdock's own environment brought up with
`scripts/atlas/devstack.py up sequences/workdock/testing/base_probe` (the probe sequence shares
`sequences/workdock/environment/`). Pinned versions:

| Component | Version | Pinned where |
|---|---|---|
| Node.js | 24.23.0 (`node:24.23.0-bookworm@sha256:9a870218441ce75f25e49dff2ab2a8eefd47004b77da810b4b51986adf4cffcc`) | Dockerfile; `engines.node` `>=24 <25`; `bin/dockctl` refuses another major |
| pnpm | 9.15.9, corepack prepared in `COREPACK_HOME=/opt/corepack` | Dockerfile; `packageManager` |
| TypeScript | 5.9.3 | `pnpm-lock.yaml` |
| Fastify | 5.12.8, `fastify-plugin` 5.1.0, `@fastify/cookie` 11.0.2, `@fastify/static` 8.3.0, `@sinclair/typebox` 0.34.52, `@fastify/type-provider-typebox` 5.2.0 | lockfile |
| node-postgres | `pg` 8.23.1 | lockfile |
| React, React DOM | 19.1.10 | lockfile |
| Vite | 7.3.8, `@vitejs/plugin-react` 5.2.0 | lockfile |
| Playwright | 1.65.2: Python `playwright` (grader venv) and `@playwright/test` (lockfile); headless shell build 1255 in `/opt/ms-playwright` | Dockerfile, lockfile |
| Postgres | 17.12 (`postgres:17.12-alpine@sha256:f9cf3e1f0066f0eb0c48707d864f0ac5941e9ff454a072077d97a4d278d07d73`, toy-compose's digest) | docker-compose.yaml |
| Grader venv | pytest 8.4.1, psycopg 3.2.3, playwright 1.65.2 (Python 3.11, Debian bookworm) | Dockerfile |

```
bash sequences/workdock/testing/fact_probes/run_all.sh          # all, or: run_all.sh P2 B4
```

Library facts (P1 to P5, P7) ran in the main image with `docker run --network none`, in a copy of
the base repository installed offline from the image's pnpm store (so every probe also showed the
offline install). P8 ran in the stack's main container as the verifier (`devstack.py sh
--verifier`) in a scratch database. B1, B2 and B4 ran in the stack's main container (4 CPUs by
cgroup, the platform's seccomp profile, 1 GB `/dev/shm`) as the grader accounts. B3, B5 and the
grading-side times come from the platform probe (`base_probe`, WDP-1), graded by `devstack.py
check` exactly as a trial grades.

Every fact holds; no fallback was needed.

| Fact | Holds | Observed |
|---|---|---|
| P1 Fastify encapsulation | yes | A hook added inside `mainScope` ran for `mainScope`'s route and its child plugin's route, not for the sibling `extensionScope`'s route nor a root route; the same hook in a plugin wrapped with `fastify-plugin` ran for all four. |
| P2 response serialization | yes | A 201 schema `{id, title}` with a handler returning `{type, id, title, labels}`: the body was `{"id":"t1","title":"x"}`. Nested: undeclared `name` and `openTaskCount` of a nested project dropped. A declared required property missing from the value: 500 (`"title" is required!`). |
| P3 default Ajv | yes | `additionalProperties: false`: the extra property was removed, the request accepted (not refused); `default: 3` filled in; `state: "closed"` outside the union of literals: validation error, the house handler's 400 `{"error":"invalid"}`; query `n=7&ids=one` coerced to `7` and `["one"]`. |
| P4 route config | yes | In an `onRequest` hook, `request.routeOptions.config.permission` = `projects.read`; `request.routeConfig` = `undefined`. |
| P5 `useSyncExternalStore` | yes | Production Vite build, Chromium 1255: the uncached selector left `#root` empty and logged `Minified React error #185`; the cached selector rendered 3 items with no error. |
| P7 TS 5.9 NodeNext | yes | `./lib` without extension: TS2835; a JSON import without the attribute: TS1543; with `.js` and `with { type: "json" }` it compiled and ran (`1 probe`). |
| P8 `DROP TABLE` under a view | yes | `cannot drop table legacy_settings because other objects depend on it`, `DETAIL: view workspace_flags depends on table legacy_settings`; `DROP ... CASCADE`: `NOTICE: drop cascades to view workspace_flags`; the reader then failed: `relation "workspace_flags" does not exist`. |

Build facts:

| Fact | Holds | Observed |
|---|---|---|
| B1 offline install as `wdbuild` | yes | `pnpm install --offline --frozen-lockfile` of the whole workspace (175 packages) as uid 2401 from the root-owned store (no group- or other-writable file in it): 2.1 s (budget 30 s); 2.1 s again inside grading (WDP-1, `checkout_install_sec`). The image also runs it as `wdbuild` at build time (`/opt/workdock-grader/checkout`). B1's tarball fallback is not needed and not built. |
| B2 build times | yes | Base source in a fresh trusted checkout, as `wdbuild`, 4 CPUs: `tsc -b` + `vite build` 3.5 s cold (budget 60 s); a second tree hard-linked from the same installed checkout 3.5 s (budget 40 s). In grading (WDP-1): tsc 2.3 s + vite 1.1 s per build, hand-over 0.4 s. |
| B3 Chromium under `cg.browser(origin, user="wdbrowser")` | yes | WDP-1: the browser started in 0.4 s; every `chrome-headless-shell` process ran as uid 2402 without `--no-sandbox` (sandbox on, the platform's seccomp profile, `apparmor_restrict_unprivileged_userns = 0`); `example.com` was blocked and listed in `Browser.blocked`; signing in, reading the project page and the palette took 1.9 s. |
| B4 one headless shell for both Playwrights | yes | `chromium-headless-shell` revision 1255 in both `@playwright/test` 1.65.2 (`playwright-core/browsers.json`) and Python playwright 1.65.2's driver; Node's `chromium.launch({ chromiumSandbox: true })` as uid 2402 from `/opt/ms-playwright` rendered a page; processes uid 2402, no `--no-sandbox`. |
| B5 reset times | yes | Setup reset of `db` 2.0 to 2.2 s (setup.sh report); grade-time reset 1.9 s (`grade_reset.timings.total`, restart to healthy 1.8 s); `devstack.py reset` wall time 4.7 s with compile and token hand-off. Budget 10 s each. |
| B6 grading run at WD-08 | not yet measurable | Needs the WD-05 to WD-08 references (BUILD phase 3). The platform probe's whole grading run, which does what one ticket's grading does (grade-time reset, trusted checkout, two builds, trusted deploy, floor verify, API checks, a browser session with four pages, a scratch database), took 25.6 s; a WD-08 run with regression lists of three tickets is estimated at well under 600 s. To be timed in phase 3. |

The base itself, as setup runs it (`bin/dockctl deploy --all` from a reset, in the agent's shell):
6.0 s (setup.sh report; budget 90 s). Components measured separately in the stack: deps 1.0 s with
`node_modules` present, 5.8 s without; migrations 0.4 s on a fresh database; seed 0.2 s; build
3.5 s. `dockctl verify` on the base: 0.35 s (design: about 3 s).
