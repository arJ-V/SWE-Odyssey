# workdock

A chain sequence of eight tickets on one system: a multi-tenant team workspace (projects, tasks,
labels, macros, a command palette, extensions loaded from manifests, one permission map, a
normalized client cache) in TypeScript (React 19 client, Fastify 5 API, a shared package) on
Postgres 17, on the compose platform (`docs/design/PLATFORMS.md`), with Playwright and headless
Chromium in the grading path. Tool: `dockctl`. Ticket prefix: `WD`. The design, the house
mechanisms, the grading model and the build records are in `docs/design/workdock/SEQUENCE.md`; the
ticket designs in `docs/design/workdock/tickets/`.

## The chain

| ID | Kind | Title | What the reference does |
|---|---|---|---|
| WD-01 | fix | New tasks show up twice | Task writes answer with the shared `TaskSchema`; `H4-entity-shape` covers every method, status and command result |
| WD-02 | feature | Pin projects to the sidebar | `sidebar_pins`, `GET /pins`, `core.project.pin`/`unpin`; the core archive command drops pins |
| WD-03 | change | Extensions get only the data they declare | Manifest `capabilities`, the capability table, a per-extension facade (403 `capability_denied`), `ext.run` with the target's access, `H1-capabilities` |
| WD-04 | removal | Retire the legacy settings page and its store | `workspace_settings`, the settings API and page; values carried as the app read them; both views over the old store rebuilt and BI's materialized view (production) made again with its index and grant, guarded; the old table dropped |
| WD-05 | incident | A guest ran admin-only commands | The guard at the root, failing closed; the dispatcher checks the person making the request; shared macros run with the runner's rights (and are recorded as the runner's); a token acts with its owner's current role; a gate rule for `ext.fastify` routes |
| WD-06 | feature | Bulk archive | `bulk-archive.archive` running core's archive per project through `ext.attempt`; selection in the project list |
| WD-07 | change and incident | Workspaces can switch extensions off | Switches in the settings API and page, read per request for sessions and tokens and checked at every dispatch point and in search; harbor-legal's switch, stored by ops under a mistyped id (production), repaired by a migration; the palette follows `me` |
| WD-08 | incident | Demoted admins keep their powers | Roles read per request; the session snapshot, its trigger and function dropped; an access tag that makes the open app fetch `me` again; Noor's changes after her demotion (time in compliance's log, production) put back by a migration |

## Layout

- `environment/`: the compose file (main, db, controller), the Dockerfile (Node 24, pnpm 9 with an
  offline store, the grader venv with Playwright and Chromium, the grader accounts `wdbuild` and
  `wdbrowser`), the platform files (Postgres init with the `directory` schema and the reader role)
  and `repo/`, the base.
- `tickets/WD-0N/`: `ticket.md`, `ticket.toml`, `gold.patch`, `hints.md`, `known_bad/` and `tests/`
  (the grader, `run.sh` and a copy of `wd_lib.py`).
- `testing/`: `wd_lib.py` (the graders' master copy; `sync_helpers.sh` copies it into every
  ticket), `gate_mutations.py`, `fact_probes/` (P1 to P8, B1 to B5, `RESULTS.md`), `base_probe/`
  (WDP-1, the platform probe) and `reachability/` (the L1 probes of the hardening, `RESULTS.md`).

## Version 2 (2026-12-06): production behind the wall, and growth

- **Production** is generated in the image's `production` build stage
  (`environment/platform/production/world.py`, `build.sh`) and restored by the db service's initdb
  (`environment/platform/initdb/30-production.sh`): 40 workspaces, about 1,800 people, 41k tasks, 219k
  activity events, tokens, comments, templates, the Inbox, search documents, and other teams' objects
  (BI's `reporting` schema, compliance's `audit` log). The repository seeds reference data only.
- **Growth**: the repository is about 1.18 M characters (from 251k): API tokens and the public API,
  comments and templates, notifications and search, the client, the ops console and tests, docs
  (`GROWTH-PLAN.md`, `GROWTH-LOG.md`).
- Forced production cruxes: WD-04, WD-07, WD-08; round 3 (2026-12-09) adds WD-02 (the mobile app's
  favourites, in the mobile team's schema) and WD-05 (the purged labels, from BI's nightly copy and
  that morning's activity). Design: `docs/design/workdock/HARDENING-V2.md`, "Round 3: harder". Static-leak results in
  `testing/static_leak/RESULTS.md`; the build record in `docs/design/workdock/HARDENING-V2.md`,
  "v2 build".
- `testing/regen.py` carries golds and known-bads across base changes (`registries` after any
  manifest change).

## Hardening (2026-12-05)

Applied at full strength to WD-02 to WD-08, WD-01 trimmed (L3), following
`docs/design/HARDENING.md`; details, source tags and the blind fairness passes in
`docs/design/workdock/SEQUENCE.md`, "Hardening (2026-12-05)", and each ticket's design file.

- **Requests (L3).** Symptom or need, pinned interfaces, and one sentence that the house rules and
  recorded contracts hold; the sentences that named the crux (WD-05, WD-06, WD-07, WD-08) are gone.
- **Facts only experiment shows (L1), base changes.** The session snapshot is written by a database
  trigger (WD-07, WD-08); the old settings store holds values the old page saved (`on`, a blank
  name) and is read by a second view that names every workspace (WD-04); larkspur holds the
  incident's shared macro (WD-05); a refusal caught around `ext.run` fails the caller with 409
  `rolled_back`, and `ext.attempt` is the way to carry on (WD-06); archiving takes a project's tasks
  out of My tasks (WD-06); the switch table has rows for an extension no longer installed (WD-07);
  `export-csv` reads labels in a helper file, only for labelled tasks (WD-03); the directory sync
  writes roles straight into `memberships` (WD-08).
- **Rules, not procedures (L4).** The command and extension runbooks lost their numbered steps;
  the architecture changelog no longer gives away the palette memo.
- **New checks.** WD-03 helper-file gate probe; WD-04 carry-over of `on` and a blank name; WD-06
  My tasks after a bulk archive; WD-07 a stored switch for an uninstalled extension; WD-08 a role
  written in the table.
- **New known-bads.** `gate-server-only`; `on-not-carried`, `blank-name-carried`,
  `directory-dropped`; `catch-around-run`, `my-tasks-not-invalidated`; `lists-switch-rows`;
  `drop-column-keep-trigger`, `refresh-snapshot-on-patch`.

**Fresh difficulty (estimate, frontier model, not screened).** WD-01 3 to 5 min; WD-02 6 to 9;
WD-03 7 to 10; WD-04 10 to 14; WD-05 9 to 13; WD-06 10 to 15; WD-07 9 to 13; WD-08 10 to 15. The
added minutes come from finding out (reading the live rows and a refused drop, running what a
guest is offered, running a batch with a skip, finding the trigger behind the snapshot, roles
written outside the API), which the experienced arm keeps from earlier tickets where the same
mechanism was met (the trigger in WD-07 for WD-08, the archive orchestration in WD-02 for WD-06).

## Validation

No model was run. Every number is from 2026-12-05 on odyssey-build-3 (32 CPUs), two Harbor trials
at once, after the hardening (final graders, golds and known-bads; the last base change, one line
of the roles runbook, came after WD-06 and WD-08 were compiled and touches no graded behaviour; the
chain validation below ran on the final files).

`validate_ticket.py <ID> --sequence sequences/workdock --offline` (each ticket from its start state,
in its own containers): doing nothing scores 0 with every fail-to-pass test failing and every
pass-to-pass test passing, the reference scores 1, and every known-bad scores 0 failing the checks
it targets, with no grader error or tampering flag.

| ticket | conditions | known-bads (new) | validation (min) | grade, reference (s) | grade, slowest condition (s) |
|---|---|---|---|---|---|
| WD-01 | 6 | 4 | 5.3 | 25 | 52 |
| WD-02 | 7 | 5 | 7.7 | 38 | 63 |
| WD-03 | 8 | 6 (1) | 7.8 | 43 | 44 |
| WD-04 | removal | Retire the legacy settings page and its store | `workspace_settings`, the settings API and page; values carried as the app read them; both views over the old store rebuilt and BI's materialized view (production) made again with its index and grant, guarded; the old table dropped |
| WD-05 | incident | A guest ran admin-only commands | The guard at the root, failing closed; the dispatcher checks the person making the request; shared macros run with the runner's rights (and are recorded as the runner's); a token acts with its owner's current role; a gate rule for `ext.fastify` routes |
| WD-06 | 13 | 11 (2) | 23.4 | 70 | 155 |
| WD-07 | change and incident | Workspaces can switch extensions off | Switches in the settings API and page, read per request for sessions and tokens and checked at every dispatch point and in search; harbor-legal's switch, stored by ops under a mistyped id (production), repaired by a migration; the palette follows `me` |
| WD-08 | incident | Demoted admins keep their powers | Roles read per request; the session snapshot, its trigger and function dropped; an access tag that makes the open app fetch `me` again; Noor's changes after her demotion (time in compliance's log, production) put back by a migration |

Per step: platform reset 1.9-2.5 s, setup 7.1-8.8 s (20-23 s on a trial's first step). The
graders' caps hold: the slowest grading run is 155 s against the build fact B6's 600 s and the
900 s verifier timeout; trusted builds keep their 2 GB heap and 240 s limit (`wd_lib.build`).

The platform probe (WDP-1, `devstack.py check`) scores 1 with its reference and 0 doing nothing on
the new base; the fact probes P1 to P5, P7, P8, B1, B2 and B4 all hold (`testing/fact_probes/
run_all.sh`). The reachability probes: `testing/reachability/RESULTS.md`.

`validate_chain.py sequences/workdock --offline --paired` (the whole chain as one task, then each
ticket as a fresh task in new containers): the reference scores 1 on every step, doing nothing
scores 0 on every step with clean failures (the regression checks of earlier tickets passing), and
the reference scores 1 on every fresh task, with no grader error, tampering flag or internet.

| step | grade, reference (s) | grade, nothing done (s) | fresh task: setup / grade (s) |
|---|---|---|---|
| WD-01 | 24 | 51 | 20.8 / 23 |
| WD-02 | 37 | 63 | 20.2 / 38 |
| WD-03 | 43 | 39 | 20.9 / 43 |
| WD-04 | removal | Retire the legacy settings page and its store | `workspace_settings`, the settings API and page; values carried as the app read them; both views over the old store rebuilt and BI's materialized view (production) made again with its index and grant, guarded; the old table dropped |
| WD-05 | incident | A guest ran admin-only commands | The guard at the root, failing closed; the dispatcher checks the person making the request; shared macros run with the runner's rights (and are recorded as the runner's); a token acts with its owner's current role; a gate rule for `ext.fastify` routes |
| WD-06 | 70 | 154 | 21.0 / 69 |
| WD-07 | change and incident | Workspaces can switch extensions off | Switches in the settings API and page, read per request for sessions and tokens and checked at every dispatch point and in search; harbor-legal's switch, stored by ops under a mistyped id (production), repaired by a migration; the palette follows `me` |
| WD-08 | incident | Demoted admins keep their powers | Roles read per request; the session snapshot, its trigger and function dropped; an access tag that makes the open app fetch `me` again; Noor's changes after her demotion (time in compliance's log, production) put back by a migration |

The hint test and the knowledge probe (`docs/design/BUILD.md`, phase 5) have not been done.

