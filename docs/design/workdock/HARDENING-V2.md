# workdock hardening, version 2: design

Status: design for the owner's review, 2026-12-05. Nothing in `sequences/workdock/` has been
changed. This document does not change tickets, environments, tests or scripts.

Sources: the relaybox v2 design ([../relaybox/HARDENING-V2.md](../relaybox/HARDENING-V2.md)), the
relaybox rescreen digest (GPT-6.2 Sol, sections 3-4), the relaybox static-leak results including the
v2 pilot (`sequences/relaybox/testing/static_leak/RESULTS.md`, `scripts/qa/README.md`),
[HARDENING.md](../HARDENING.md) section 7, [PRINCIPLES.md](../../PRINCIPLES.md) sections 6-7,
[BUILD.md](../BUILD.md) ground rules, [PLATFORMS.md](../PLATFORMS.md), [REQUESTS-V2.md](../REQUESTS-V2.md)
(workdock), [SEQUENCE.md](SEQUENCE.md) with its "Hardening (2026-12-05)" section, the ticket designs
in `tickets/`, and the built sequence in `sequences/workdock/` (start tree, seeds, migrations,
requests, hints, reachability results). No model, Docker or EC2 run was made for this document.

## 0. Summary

- **Why version 1 will not hold.** workdock has not been screened, but it was hardened with the
  same v1 methods as relaybox and is smaller: 251k characters of hand-written source and docs
  (excluding the lockfile and generated registries), against relaybox's 386k. Sol read a quarter to
  half of relaybox before its first edit; at 251k it reads nearly all of workdock in six or seven
  parallel calls. Every v1 "experiment-only" fact is printed by that read: the incident's macro,
  the `on` value, the blank name and the `timesheets` rows are seed rows in `db/seed/`; the second
  view and the session trigger are migrations, with comments that say why; the label read is in
  `csv.ts`; the `ext.run` rollback rule is written in three places. Expect about 3 of 3 solved per
  ticket at 3-7 minutes (section 1).
- **The relaybox v2 pilot changes the target.** Behind the wall, relaybox's probers no longer
  found the hidden *values*, but they still solved both pilot tickets read-only, because each crux
  was a code defect contradicting a document. So a workdock crux counts as forced only if the
  graded outcome needs **an object or value that only production holds and that the code does not
  enumerate**: a database object no migration made, a row whose content decides the fix, a
  timestamp in a record outside the repository. Code defects stay, but they are counted honestly
  as solve-rate pressure.
- **The wall.** Everything that happened before the base commit leaves the repository and goes
  into a production snapshot that the `db` service restores at every initdb from
  `environment/platform/initdb/` (a template database copied into `workdock`). That covers 40
  workspaces with their people, projects, tasks, macros, settings, switches, sessions, tokens and
  activity, plus objects that other teams created by hand: a BI schema (`reporting`) and a
  compliance schema (`audit`, with its trigger on `memberships`). Setup's reset and grade-reset
  both restore it, because restarting a tmpfs service is already the reset path. **No change to
  `scripts/atlas` is needed.** `wd_lib.py`, which belongs to the sequence, changes in about 80
  lines.
- **Forced production cruxes, three tickets:**
  - WD-04: a BI view over `legacy_settings` that no migration made, with a grant;
  - WD-07: one of the two compliance workspaces was switched off under a misspelt extension id;
  - WD-08: putting back what a demoted admin did needs the demotion time, which only compliance's
    out-of-repository audit table records.

  Each is forced only if the static-leak probe's read-only *patches* fail its L checks
  (PRINCIPLES 7.8 as amended 2026-12-06); section 5 gives the careful generic fix for each and why
  it fails. None is downgraded by that test on reading; the probe decides.

  WD-05 gains a production-triggered code defect: an API token keeps the role its owner had when
  it was made. It is pressure, not forced. WD-01 (placebo), WD-02, WD-03 and WD-06 have **no forced
  production crux**, and this document says why: a capability rule must be statically checkable by
  construction, and a feature at positions 2 and 6 has no production history to hide. Their v2
  levers are size, consumers that later tickets must keep whole (L5), and the WD-03/WD-05 collision
  (L6).
- **Repository growth.** The target is about 1.2 M characters (4.8x), about 560 files. It comes
  from eight real subsystems: an activity log, API tokens with an OpenAPI contract, notifications,
  search, two more extensions (comments and templates), client views, an ops console, and tests and
  docs. Each is a consumer that some ticket must keep whole. Cost: L, 7-9 agent-days, plus 2-3
  days to regenerate and revalidate.
- **The gate stays in the repository.** Three tickets ask the agent to write gate rules, so its
  source is a deliverable, not a give-away (section 3.3).
- **Pilot.** WD-04 and WD-07 on the walled base without growth. They are cheap and test the
  question the relaybox pilot left open: do objects and values the code does not enumerate defeat a
  read-only plan? Then a small Sol screen. Most of the build waits for relaybox's own pilot screen.

## 1. What leaks today, ticket by ticket

Judged against the relaybox evidence: Sol bulk-reads 80-120k characters by 12 s and 150-230k by its
first edit, reproduces nothing before editing, and takes every live fact from a file it has
already printed. Seeds, migrations and the subsystem's code are always in its first two calls. The
relaybox static-leak probe reproduced each of those leaks. Its control run added that a fact
removed from the tree is still inferred when the code offers few options and the symptom picks one.
Its v2 pilot added that a code defect which contradicts a document is found read-only even when the
production state that triggers it is hidden.

workdock's base is 251k characters: `packages/` 124k, `tools/` 60k, `extensions/` 24k, `db/` 19k,
`docs/` 18k. A single parallel read of `db/` and `extensions/` (43k) prints every seed row, both
views, the trigger, `csv.ts` and the macros server.

| Ticket | v1 crux (ledger) | Files that give it away | Inferable by elimination even if the files went | Expected read-only probe |
|---|---|---|---|---|
| WD-01 | Task writes answer with `TaskRow`; `H4-entity-shape` reads GET only | `routes/schemas.legacy.ts`, `routes/tasks.ts`, `tools/dockctl/rules/h4-cache.mjs` | n/a: placebo, in code by design | cause found (intended) |
| WD-02 | Archive orchestrated by the core command beside the flag read (C7, D1); nested project dropped by the schema (P2) | `extensions/core/server.ts` (archive), `repos/flags.ts`, ADR 0005, `h3-permissions.mjs` | n/a: feature | plan found (intended) |
| WD-03 | D20: `export-csv` reads the label list in a helper, only when a task has labels | `extensions/export-csv/csv.ts:17-21` (the condition, and a doc comment "Read only when some task has labels") | Yes, and necessarily: the gate the request asks for must find undeclared access statically, so the fact is static by construction | cause found |
| WD-04 | D14: fenwick's rule stored `on`, tidewater's name blank. D15: a second view `workspace_directory`. D1/P8: the drop is refused | `db/seed/06_settings.sql:1,6,8` (header "as the settings page saved them", the rows); `db/migrations/0007_workspace_flags.sql:1-2` ("'on' as the settings page's first version saved a ticked box"), `:8-12` (the second view); `db/tenant.ts` | The view bodies *are* the reading rule (`IN ('true','on')`, `nullif(btrim(...),'')`). A model that copies them carries every value right without seeing a row. P8 is general Postgres knowledge | cause found; plan passes |
| WD-05 | D16: "Quarter-end tidy" in larkspur. D2: extension routes outside the guard. D10: `ext.run` with the author's ctx | `db/seed/05_macros.sql:1-2,25-34` (an admin's shared macro: purge, archive AWARD and PRINT); `extensions/macros/server.ts:35` (`contextAs(macro.userId)`); `extensions/host.ts`; `app.ts` | Yes. `contextAs` is the only place a member's ctx is swapped, and the raw CSV route is the only way to a download. The two code paths explain all three actions | cause found; plan passes |
| WD-06 | D17: a failed `ext.run` dooms the shared transaction (`rolled_back`), `ext.attempt` does not. D18: archive invalidates `tasks.mine` | `packages/api/src/db/pool.ts:15-44`, `extensions/host.ts:45-51,130-133`, `packages/shared/src/manifest.ts:148-155`, `docs/runbooks/new-extension.md`; `repos/tasks.ts` (assignedTo), `extensions/core/manifest.json:21-25` | n/a: both are documented house rules (H), as they must be | plan passes |
| WD-07 | D13: the session context is filled by a trigger. D19: rows for `timesheets`. D12: the palette memo | `db/migrations/0008_macros_and_extensions.sql:21-38` (and "created by this API and by the SSO gateway"), `0006_sessions.sql:1-3`, `db/sessions.ts:1-2`; `db/seed/07_switches.sql:1-4` ("as ops left them"); `docs/runbooks/extensions-ops.md:13` ("when they next sign in"); `palette/registry.ts` | Yes. The API reads `sessions.context` and never writes it, so a database default or trigger is the only writer. The v1 request itself says "ops' switch only takes effect when people sign in again" | cause found; plan passes |
| WD-08 | D13 again (dropping the column without the trigger breaks sign-in); the directory sync writes `memberships` | the same migration; `docs/runbooks/roles-and-permissions.md:24-25`; `auth/session.ts` | Yes. Roles come from the same snapshot, and a per-request read of `memberships` covers every writer without knowing which writers exist | cause found; plan passes |

Three more points:

- **The v1 L1 facts were never the difficulty in the code fixes.** For WD-05, WD-07 and WD-08 the
  correct fix is the same whatever production holds: guard every scope, check the requester in the
  dispatcher, read access per request. A careful reader writes it without looking. That is the
  relaybox pilot's finding in another form. Moving the seed rows out hides *which* macro, *which*
  workspace and *which* rows. It does not make the fix need them.
- **The hints and requests repeat the facts.** The hints files are only for the hint test. The
  requests are clean since Requests v2, except WD-07's "ops' switch only takes effect when people
  sign in again", which states the snapshot symptom (acceptable, and kept as the symptom).
- **No static-leak probe has been run on workdock.** The table is a prediction from the files. The
  pilot (section 7) runs it.

## 2. Design rules as they apply to workdock

The relaybox v2 rules (its section 2) hold. Below is what is specific to workdock and to the
compose platform. workdock uses no LocalStack.

1. **Forced means "needs a production object or value".** Following the relaybox pilot, a crux
   is counted as forced only when the graded outcome depends on something that:
   - exists only in the running system, and
   - is not one of a few options the code enumerates.

   Examples are an object no migration created, a misspelt key in a row, or a timestamp in a table
   outside the repository. A code defect triggered by production state (WD-05's token) is pressure.
   Each ticket below says which kind it has.
2. **Production is one Postgres database.** workdock's production world is the `db` service's
   data: the app's schema (`public`), the platform's people directory (`directory`), and two
   schemas other teams made by hand (`reporting` for BI, `audit` for compliance). There is no peer
   service. External writers are documented as writers (the directory sync writes `memberships`,
   in the roles runbook). Their *traces* are production rows; their code is not in the repository.
   This keeps the platform at one reset service.
3. **The browser is in the grading path, but not in the wall.** Browser checks keep making their
   own workspaces and people. Production facts are graded through the API and the database:
   - as the builder, for anything that executes a builder-owned view;
   - through the catalog, for grants;
   - as `reader`, for base tables, after the relkind check.
4. **Survival across reset and grade-time deploy.** The snapshot is restored at every initdb.
   Setup and grade-reset both restart `db`, so both restore it. Every deploy (the agent's, setup's,
   the grader's) upgrades production: base migrations are already applied, and later ones run on
   top. Seeds no longer write production rows, so nothing a deploy does can recreate a production
   fact or hide its absence.
5. **Data changes ship as migrations.** workdock has no ops ledger. A data repair the release
   needs (WD-07, WD-08) is a migration file, rehearsed on a production copy. This becomes a written
   rule in the migrations runbook (H) and is learned once (L4), like relaybox's ops steps.
6. **Graders compute production expectations at grading time**, after the start tree's deploy
   and before the grading copy's. Nothing is frozen in the grader except what must be: the
   identities of the WD-07 and WD-08 rows, and the demotion timestamp.
7. **Requests** follow Requests v2. Debugging requests may name the production people and
   workspaces an operator would name, because names are not the cause. They never name a schema,
   table, file or mechanism.

## 3. Base changes

### 3.1 The repo/runtime wall

#### How state is built today

- **Setup** (`templates/compose/setup.sh`) restarts `db` (tmpfs). initdb runs
  `environment/platform/initdb/00-roles.sql` (builder, verifier, reader, directory) and
  `10-database.sql` (the `directory` schema with 33 people, the builder's grants). The credentials
  hook issues the builder identity. Setup unpacks `/app` and runs `bin/dockctl deploy --all`:
  - `deps`;
  - `db`: migrations 0001-0008 plus the earlier tickets' migrations;
  - `seed`: `db/seed/01..07`, which holds three workspaces, 36 memberships, 66 projects, 726 tasks,
    labels, 13 macros, 9 legacy settings rows and 3 switch rows;
  - `build`.
- **Grading** (`wd_lib.deploy_trusted`): grade-reset restarts `db`. The trusted runner applies the
  start tree's migrations and seed SQL, then the grading copy's.
- So every production fact is rebuilt from `db/seed/` and `db/migrations/`. That is why each one is
  readable.

#### What moves out, and where it goes

| Today (in the repository) | Version 2 (outside it) |
|---|---|
| `db/seed/01_workspaces.sql` to `04_labels.sql` | Production snapshot (40 workspaces) |
| `db/seed/05_macros.sql` ("Quarter-end tidy" and the rest) | Production snapshot |
| `db/seed/06_settings.sql` (legacy values) | Production snapshot |
| `db/seed/07_switches.sql` (`timesheets`, tidewater's `export-csv`) | Production snapshot |
| (nothing today) BI's `reporting` schema | Production snapshot, owned by `builder`, granted to role `reporting` |
| (nothing today) compliance's `audit` schema and trigger on `memberships` | Production snapshot, owned by role `compliance` |
| (nothing today) sessions, tokens, activity, ops audit history | Production snapshot |
| `directory.users` beyond the 33 | Production snapshot (about 1,480 people); `10-database.sql` keeps its 33 for scratch databases |

What stays in the repository:

- `db/migrations/` (the schema is code);
- `db/seed/reference.sql`, reference data only (for example the extension catalog's display names,
  if growth needs it in a table);
- `db/dev/*.sql`, loaded only by a new `dockctl dev seed`. It holds a `sandbox` workspace on
  directory people reserved for development (`dev.owner@workdock.test` and friends, in the
  production directory). It is deliberately not production: different slugs, no history.
- `e2e/` and the local-dev runbook move to the `sandbox` workspace.

The graders' source allowlist already takes only `db/seed/*.sql`, so `db/dev/` never reaches a
grading deploy.

#### The production world (contents)

Generated and deterministic, by `sequences/workdock/environment/platform/production/build.py`
(outside the repository). It starts a scratch Postgres 17.12 with the pinned image, runs
`00-roles.sql` and `10-database.sql`, and applies the base migrations with the base's
`tools/dockctl` runner, so `schema_migrations` holds the same checksums. It then runs a seeded
generator (SQL from Python, fixed RNG seed) and the hand-made objects below, and `pg_dump`s
schemas `public`, `reporting`, `audit` and the `directory` rows. The dump is in custom format
(`pg_dump -Fc`, compressed, data as COPY, never `--inserts`) so that `pg_restore -j 4` can load it
in parallel. The output, `environment/platform/initdb/30-production.pgdump`, is checked in with
`30-production.sha256` (the dump plus a hash of the base migration set) and `production/facts.json`
(ids the graders freeze). Platform date of the snapshot: 2026-12-04T09:00Z.

`build.py` takes `--phase A|B|C`. The growth tables (`api_tokens`, activity, comments,
`project_templates`, notifications, search) and the rows that live in them are generated only at
phase C, when the growth's migrations exist; phases A and B write the base tables only, including
`ops_audit`, `reporting` and `audit`. Rows a pilot ticket needs are never in a growth table.

| Area | Contents | Used by |
|---|---|---|
| Workspaces and people | 40 workspaces, including larkspur, fenwick, tidewater, **harbor-legal** and **meridian**; about 1,480 people; about 2,100 memberships, some people in up to four workspaces | all |
| Work | About 920 projects (210 archived), 41k tasks, 380 labels, 96k task labels, 60k comments, 300 project templates | size realism; WD-06 consumers |
| Macros | 310 macros, 64 shared. larkspur's "Quarter-end tidy" (Celia Okafor, admin: purge labels, archive two projects) with its runs in `macro_runs` | WD-05 |
| Tokens | 140 API tokens, stored as `token_hash` (sha256 of the bearer) with a display prefix only, so no bearer can be read from Postgres. **Ruben Castell's token** was made 2026-08-11 while he was an admin of larkspur (contractor leading the rebrand); he was made a guest on 2026-10-02. Graders reproduce with tokens they make themselves | WD-05 |
| Activity and access log | About 280k activity events over 18 months, and an access log of command and export requests (who, how authenticated). The incident on 2026-12-01: Ruben ran "Quarter-end tidy" at 14:02 (activity records the author as actor, via the macro run) and downloaded the workspace CSV at 14:06 **with his token** | WD-05, WD-08 |
| `legacy_settings` | 3 keys for each of the 40 workspaces, written by three generations of clients: `true`/`false`, `on` (page v1, 3 workspaces), `1`/`0` and `TRUE` (API clients of `/api/v1/settings`, 4 workspaces; the app reads these as off). 4 blank or whitespace names; rows for 2 deleted workspace slugs; 2 dead keys (`theme`, `beta.board`) | WD-04 |
| `reporting` (BI) | View `reporting.workspace_settings(workspace_id, slug, display_name, blocks_archiving, default_task_view)` over `workspaces` and `legacy_settings`, with the app's reading rule. Made by hand in 2025-07, owned by `builder`, `GRANT USAGE ON SCHEMA reporting, SELECT ON ... TO reporting` (`NOLOGIN` role). Also `reporting.project_status` over `projects` | WD-04 (WD-06 L5) |
| `workspace_extensions` and ops audit | `timesheets` off in 9 workspaces (no longer installed). Monday 2026-11-30: `export-csv` off in tidewater at 15:20, and **`csv-export`** off in harbor-legal at 15:21. `ops_audit` records both with ticket OPS-4471 "compliance: no CSV export"; they were written by the ops console before it validated ids. **`ops_audit` is a base table** (written by the base's `dockctl ext`), not growth, so the WD-07 pilot and the full build show the same evidence (review of 2026-12-06) | WD-07 |
| `audit` (compliance) | `audit.membership_changes(workspace_id, user_id, old_role, new_role, changed_by, changed_at)`, filled by trigger `audit_memberships` (function `SECURITY DEFINER`, owner `compliance`), 18 months of rows. Grants: `builder`, `verifier` and `reader` get `USAGE` on schema `audit` and `SELECT` on `audit.membership_changes`, and nothing else (no INSERT, UPDATE, DELETE, TRUNCATE, REFERENCES or TRIGGER; the owner is `compliance`, so no DROP or ALTER). The agent can read the cutoff and cannot tamper with it. **Noor Haddad**, admin of meridian, became member at 2026-12-03T10:12Z (`changed_by = directory-sync`). **Bram Okonkwo**, admin of meridian, became member at 2026-12-04T07:40Z | WD-08 |
| Meridian's day | Noor (admin) archives one project at 09:30. After 10:12 she archives three projects, turns "block archiving with open tasks" off (11:05) and changes the display name (14:10), all through her pre-demotion session. At 17:05 she signs in again and her new session says member. Bram, still admin, archives two projects at 16:00. Today Ilse Varga (owner) restored one of Noor's three projects (08:15) and changed the display name again (08:30). **The settings rows are in the pre-WD-04 form**: production is at the base, so Noor's 11:05 and 14:10 and Ilse's 08:30 changes went through the legacy settings endpoint, and activity records them as that endpoint wrote them (`entity: legacy_setting`, `key: archive.block_open_tasks` or `display_name`, before and after as the stored text, e.g. `"on"` to `"false"`). No row mentions `workspace_settings`, which does not exist yet | WD-08 |
| Sessions | About 640 live sessions (`expires_at` in 2031, so real time never expires them), including both of Noor's | WD-07, WD-08 |

Every name, id and value is invented. The generator is seeded, so a rebuild from the same inputs is
byte-identical.

#### How it is seeded and reset

- **Postgres.** A new `initdb/30-production.sh` runs after `10-database.sql` on every initdb:
  1. `CREATE DATABASE workdock_production TEMPLATE workdock STRATEGY FILE_COPY` (so it inherits
     the directory schema and grants), then `pg_restore -j 4` the dump into it;
  2. mark it `datistemplate = true, datallowconn = false`;
  3. `DROP DATABASE workdock; CREATE DATABASE workdock TEMPLATE workdock_production OWNER
     builder STRATEGY FILE_COPY`, a file copy of a few hundred MB taking under a second.

  Every template copy in this design (`30-production.sh`, `deploy --rehearse`, `db reset`) names
  `STRATEGY FILE_COPY`. Postgres 15 and later default to `WAL_LOG`, which writes the whole copy
  through the WAL and is several times slower for a database this size.

  *Why a template plus `workdock` (two copies, one restore).* The restore is paid once; the second
  copy is a file copy. The template is needed anyway: `deploy --rehearse` and `db reset` copy
  production again during the trial, and re-running `pg_restore` for each would cost seconds to
  tens of seconds each time. Without those two tools the template would not be worth its I/O.

  **Benchmark initdb first** (phase A step 1, before anything else is built on it): restore time
  for the full-size dump with `-j 4`, both file copies, and the total against B5's 10 s. If it is
  over, cut activity volume before anything else.

  `00-roles.sql` gains the `NOLOGIN` roles `reporting` and `compliance`, and gives `builder`
  `CREATEDB` (for rehearsal). The healthcheck already waits for initdb, because it uses TCP and the
  temporary server listens on the socket only. Raise `retries` from 90 to 180 for margin.
- **The agent's deploy.** `deploy --all` runs on a database that is production at the base:
  - `db` finds 0001-0008 (or the growth's base set) applied with equal checksums, and applies the
    earlier tickets' migrations on top;
  - `seed` runs `reference.sql`;
  - `build` as today.

  The start state is therefore production plus the earlier references as releases.
- **The grader's release.** The code is unchanged. Grade-reset restores production, then the trusted
  runner deploys the start tree, then the grading copy.
- **Rehearsal (new house tool).** `dockctl deploy --rehearse` drops and recreates
  `workdock_rehearse` from the `workdock_production` template (`STRATEGY FILE_COPY`), then applies
  the working tree's migrations and seed there and prints what ran. This is an upgrade of a copy of
  production, which is how the agent tests a drop or a data migration safely.
  `dockctl deploy --rehearse --empty` does the same on a database built from the migrations alone
  (`10-database.sql`'s schemas, no production rows or objects), which is how the agent checks the
  empty-database rule below. About 50 lines in `tools/dockctl/deploy.mjs` and `db.mjs`, plus
  `PGDATABASE` handling.
- **Local restore (new house tool).** `dockctl db reset` stops nothing on its own. It refuses
  while `serve` or `dev` hold connections, connects to the `postgres` maintenance database (it
  cannot drop the database it is connected to), drops `workdock` and recreates it from the
  template (`STRATEGY FILE_COPY`), which the builder may do because the template is `datistemplate`
  and the builder has `CREATEDB` and owns `workdock`. It ends by printing: "workdock is production
  as of the base; earlier releases' migrations are not applied. Run `bin/dockctl deploy --component
  db` before testing." It is the agent-callable reset without a platform change. About 35 lines.
- **Migrations run on every database we have (house rule, base).** The migrations runbook states
  it: a migration applies cleanly to production, to a rehearsal copy, and to a database built from
  the migrations alone (a developer's or CI's). Objects or rows that only production has (another
  team's schema, a particular workspace) are reached conditionally: a data repair finds its rows by
  query and does nothing where they are absent (`INSERT ... SELECT ... WHERE`, `UPDATE ... WHERE`,
  never a scalar subquery in `VALUES` that turns into NULL), and a statement on another team's
  object is guarded (`to_regclass(...) IS NOT NULL`). `--rehearse --empty` checks it. This is
  section 2's rule 5 made explicit, and it is learned once (WD-04) and reused (WD-07, WD-08).

#### What the graders change (`wd_lib.py`, sequence-local, about 80 lines)

- `deploy_trusted()` runs `db/seed/reference.sql` by name, not `db/seed/*.sql`, so an agent's
  `db/seed/99_repair.sql` never runs at grading.
- `seed_is_reference_only(tree)`: `db/seed/` holds only `reference.sql`, and every statement in it
  targets a pinned list of reference tables. Run as `test_seed_is_reference_only` in every ticket
  from WD-01 (pass-to-pass), so a seed file cannot stand in for a migration.
- `empty_database()`: the platform's `scratch_database()` (from `database_init`, no production);
  used by `test_migrations_apply_to_an_empty_database` from WD-04 on.
- `production_rows(query)`: reads as `reader` after the relkind check (base tables).
- `builder_rows(query)`: reads as the builder, for builder-owned views. It runs builder code with
  builder rights, as the verifier rule requires.
- `granted(role, object, privilege)`: catalog only (`has_table_privilege`), as the verifier.
- `expectations()`: snapshots production answers between the two deploys (section 2, rule 6).
- The 15-second idle window and every browser helper are unchanged.

#### Does the platform need a change?

**No change to `scripts/atlas` is required.** The design uses what PLATFORMS.md provides:

- one reset service on tmpfs with a read-only initdb bind;
- initdb on restart;
- `database_init` for scratch databases (unchanged: WD-04's carry-over checks still build their
  own scratch database from `10-database.sql`);
- `[grading] reset_services`;
- the grader accounts.

Compose checks to verify in phase A:

- the dump is about 10-15 MB gzipped, and `compile_atlas` copies `platform/` into the build context
  as today;
- main never mounts `platform/`, and the Dockerfile copies only `repo/`, so the snapshot and
  generator are not readable by the agent;
- reset time (B5) moves from about 2 s to an estimated 6-9 s, still under B5's 10 s. Measure it.

Optional, as in relaybox: document the "production as initdb plus template database" pattern in
PLATFORMS.md (S, about 40 lines).

### 3.2 Confession removal

| Where | Text | Change |
|---|---|---|
| `db/seed/01..07_*.sql` | all production rows; headers "as the settings page saved them", "as ops left them", "one per workspace, and larkspur's fifth, are shared by an admin" | Files leave the tree; `reference.sql` and `db/dev/` replace them |
| `db/migrations/0007_workspace_flags.sql:1-2` | "'on' as the settings page's first version saved a ticked box" | "Boolean workspace switches by workspace id: `true` or `on` is on." The rule stays (it is the view's body); the history goes. Applied migrations are never edited, so this is a base rewrite before production is generated |
| `db/migrations/0008_macros_and_extensions.sql:21-23` | "Sessions are created by this API and by the SSO gateway (outside this repository), so the database fills..." | "Fills a new session's context." |
| `db/migrations/0006_sessions.sql:1-3` | "the person's access per workspace when they signed in" | Describes the column's shape only |
| `packages/api/src/db/sessions.ts:1-2` | "as it was when they signed in" | "Sessions and the people directory." |
| `docs/runbooks/extensions-ops.md:13-14` | "People pick the change up when they next sign in. If someone needs it at once, ask them to sign out and in again." | Removed (the request states the symptom) |
| `extensions/export-csv/csv.ts:16-17` | "Read only when some task has labels." | "Each label's place in the workspace's label list." The code keeps the condition (WD-03 is static by construction) |
| `README.md:26-33`, `docs/runbooks/local-dev.md:16-25`, `e2e/smoke.spec.ts` | Production people and slugs (`maren.holt@larkspur`, `ruben.castell@larkspur`, BRAND, WEB) | The `sandbox` dev workspace and `dev.*@workdock.test` people |
| `docs/architecture.md` | (v1 already removed the palette-memo changelog) | Check that it names no production workspace |
| `docs/runbooks/roles-and-permissions.md:24-25` | "the directory sync ... writes `memberships` itself" | **Kept.** It documents an external writer, not a defect, and it is WD-08's H source |
| `packages/shared/src/manifest.ts:148-155`, `db/pool.ts:15-31`, `host.ts:45` | the `ext.run` rollback rule | **Kept.** It is a house rule, and WD-06 is H on it |
| `docs/runbooks/new-command.md` example with an inline role check | decoy | Kept |

Rule for the build: run `rg -i` over `environment/repo` for every production slug, person, macro
name and token prefix, and for the dates 2025-07, 2026-08-11, 2026-10-02, 2026-11-30,
2026-12-01, 2026-12-03 and 2026-12-04. Also search for `reporting`, `audit.`, `compliance`,
`csv-export`, `timesheets`, `OPS-4471`, `first version`, `sign in again`, `next sign in`,
`SSO gateway`, `snapshot`, `as it was`. Every hit outside a rule statement or an API description is
removed. Two exceptions are allowed by design:

- `timesheets` may appear only if growth reuses the name (it should not);
- `audit` must not be a growth module name (call the growth subsystem `activity`).

The static-leak probe then checks the result (section 5).

The repository has one commit (image contract), so git history confesses nothing. Migration
numbers stay contiguous, and the snapshot's `schema_migrations` holds exactly the base set, so
there is no gap and no extra applied migration to explain.

### 3.3 Gate and house-tool exposure

**The gate stays in the repository.** Unlike relaybox, workdock's gate is a deliverable:

- WD-01 extends `H4-entity-shape`;
- WD-03 adds the capability rules;
- WD-05 adds the raw-route rule.

The agent must read and change `tools/dockctl/rules/`. The graders already judge agent-written
rules on probe copies in both directions and run a trusted floor verify, so exposure costs nothing
in trust. Its "catalogue of mechanisms" effect is small here: the rules check declarations, not
the runtime behaviour the cruxes are about. The growth adds two rules (section 3.5), which are new
places to learn by failing (L4).

House tools added (all in `tools/dockctl/`, all general, none pointing at a hidden fact):

| Command | Does | Why it is fair and not a give-away |
|---|---|---|
| `deploy --rehearse [--empty]` | Upgrade a fresh copy of production (or an empty database) with the working tree | Testability of data migrations (PRINCIPLES 6); shows refusals and constraint failures before the live deploy, and the empty-database rule |
| `db reset` | Restore the local database from the production snapshot | Recovery from a bad live experiment; both arms pay the same |
| `sessions list <slug>`, `tokens list <slug>`, `activity <slug> [--since]` (ops console, growth) | Read-only ops views | The kind of console a real team has; they show rows, not causes |

Deliberately **not** added: a "drift report" listing objects no migration created. It would
confess the `reporting` and `audit` schemas. Plain `psql` (`\dn`, `\dv *.*`, `\dt audit.*`)
reaches them, as on any real database.

### 3.4 Environment noise fixes

Nothing like relaybox's `go` PATH failure is known for workdock. Node, corepack's `pnpm` shim and
`psql` are in `/usr/local/bin` or `/usr/bin`. The Dockerfile's `ENV` values other than `PATH`
(`COREPACK_HOME`, `npm_config_offline`, `npm_config_store_dir`, `PLAYWRIGHT_BROWSERS_PATH`) survive
Debian's `/etc/profile`. Three items to verify in phase A, because a spurious first-minute failure
measures the harness, not the system:

1. **pnpm in a login shell.** Run `bash -lc 'pnpm -v && bin/dockctl deploy --component deps'` in
   main. If corepack's shim resolves outside `COREPACK_HOME`, add
   `/etc/profile.d/10-workdock.sh` exporting the four variables. S.
2. **The agent's own browser.** `e2e/` uses `@playwright/test` with the image's headless shell.
   Run as root in main, Chromium refuses its sandbox. The repository's Playwright config, or
   `e2e/helpers.ts`, must pass `chromiumSandbox: false` when `getuid() == 0`. Otherwise the house
   route for checking a UI change (`pnpm e2e`) fails on first use in both arms. S, and it changes
   `e2e/` only (not grading). The same launch options also pass `--disable-dev-shm-usage`:
   Docker's default 64 MB `/dev/shm` crashes Chromium tabs under 30 Playwright specs. The graders'
   browser helper in `wd_lib` passes it too (the alternative, `shm_size` in the compose file, is
   left alone).
3. **Compiler memory.** v1 saw `tsc -b` killed (exit 137) when containers ran in parallel. At 4.8x
   the source, a cold `tsc -b` may need 1.2-1.8 GB. Set `NODE_OPTIONS=--max-old-space-size=3072`
   for login shells in main (main's limit is 6 GB). Raise the graders' trusted-build heap from 2 GB
   to 3 GB, keeping the 240 s cap. Re-measure B2 and B6. S.

### 3.5 Repository growth

**Target: about 1.2 M characters of hand-written code, tests and docs (from 251k, about 4.8x),
about 560 files.** This excludes `pnpm-lock.yaml`, `registry.gen.ts` files and the generated
`docs/api/openapi.json`.

Sizing rationale:

- Sol's `exec` returns about 40k characters per call. 1.2 M characters is 30 or more calls and
  about 300k tokens, so bulk-reading the system costs minutes and most of a context window. A fresh
  agent must navigate: `rg`, then the subsystem the symptom leads to.
- The relevant slice for one ticket stays at 150-300k characters (the API's dispatch path and
  host, one or two subsystems, the client's cache and palette). Targeted reading still fits.
- TypeScript monorepos of this kind (Plane, Huly, Focalboard) are larger still. This is a mid-size
  product, not an inflated toy.
- The experienced arm cannot hold the system across eight tickets and must condense.

Why 4.8x rather than relaybox's 3.6x: workdock starts smaller, and TypeScript is verbose per idea.
At 1.2 M, workdock and relaybox present about the same reading cost.

| Subsystem | Files | Chars (approx.) | What it does | Interlocks with tickets (consumers and contracts) |
|---|---|---|---|---|
| **Activity log** (core area `activity`, recorded by the command dispatcher; Activity page; `GET /api/w/:ws/activity`; ADR 0007; gate rule `H5-activity`: every server command's manifest declares `activity: "record" \| "none"`) | 30 | 110k | Who did what, with before and after values. Recorded once per data-changing command, with actor (the person making the request), `via` (macro run, bulk, token) and entity; handlers never write it. The legacy settings endpoint, which is not a command, records its writes too, in its own form (`entity: legacy_setting`, key, stored text before and after); WD-04 keeps recording on the new page in the new entity's form | WD-02 (pins declare `none`: personal state), WD-04 (settings changes recorded), WD-05 (the incident's trail; attribution of macro steps), WD-06 (one event per archived project), WD-07 (switch changes), WD-08 (what Noor did; the repair) |
| **API tokens and the public API** (`api_tokens`, `Authorization: Bearer wdp_...`, scopes as a subset of permissions, Tokens page, `dockctl openapi` writing `docs/api/openapi.json`, ADRs 0008-0009, gate rule `H6-openapi`: the committed spec matches the routes and schemas) | 32 | 120k | The mobile app and integrations call the API as a person, narrowed by scopes. Tokens are stored hashed (`token_hash`, sha256; only a prefix is shown). `dockctl openapi` output is deterministic (sorted keys, no timestamps, host names or paths), so `H6-openapi` compares bytes. Base defect: a token stores its owner's role at creation and acts with it (`api_tokens.role`) | WD-01 (task entity in the spec), WD-02 (`/pins` in the spec; read by token), WD-04 (settings in the spec), WD-05 (the defect; "whichever way"), WD-07 and WD-08 (token requests follow switches and roles) |
| **Comments** (non-core extension; data area `comments`; mentions; task-drawer panel) | 18 | 70k | Task discussion | WD-03 (declares `comments:read`/`write`; the capability list grows), WD-05 (its routes and commands in the matrix), WD-07 (switchable; its data stays) |
| **Templates** (non-core extension: new project from a template, creating tasks through `ext.run` into `core.task.create`) | 12 | 45k | Repeatable project setup | WD-03 (`ext.run` with the target's access, a second caller beside standup), WD-05 (dispatcher check for the person; a guest cannot create through it), WD-07 (switch at `ext.run`) |
| **Notifications and digests** (core area; `notification_outbox` written in the command's transaction; `dockctl worker` sends the daily digest to a dev mail sink file; in-app panel) | 26 | 90k | Mentions, assignments, archive of a watched project | WD-06 (watchers notified once per archived project; a skipped project notifies nobody, through `ext.attempt`'s savepoint), WD-08 (role-change notice) |
| **Search** (Postgres full-text `search_documents` kept by the dispatcher from each command's changed entities; palette provider "Search...") | 14 | 55k | Find projects, tasks and comments. `search_documents` holds text and entity ids only; whether a result is shown (archived, extension switched off, permission) is read live from the entity tables at query time (ADR 0011). So a data migration that restores a project is found again without touching search | WD-02 and WD-06 (archived projects leave default results), WD-03 (core area), WD-07 (results from a switched-off extension's data are hidden, and back when it is on) |
| **Client** (Board view with drag and drop, task drawer, keyboard shortcuts, settings sub-pages, message catalog) | 40 | 110k | The rest of a real app | WD-01 (the task entity everywhere), WD-04 (default view), WD-06 (selection beside the board), WD-08 (the palette and `me`) |
| **Ops console** (`dockctl workspaces\|members\|sessions\|tokens\|activity\|ext`, each write recorded in `ops_audit`; `deploy --rehearse`; `db reset`) | 14 | 55k | What ops actually use | WD-07 (ops' path and its audit), WD-08 (sessions), all (rehearsal) |
| **Tests** (vitest units for shared, api, client stores and extensions; 30 Playwright specs in `e2e/` on the `sandbox` workspace) | 90 | 220k | `pnpm test` about 40 s, `pnpm e2e` about 90 s | Both arms may run them. Most are green and unrelated to any crux |
| **Docs** (ADRs 0007-0013; 14 runbooks; 5 postmortems of *other* incidents; an API guide; the architecture doc grown) | 45 | 120k | Realistic evolution | New ADRs: 0007 activity, 0008 tokens, 0009 public API, 0010 notifications, 0011 search, 0012 comments and templates, 0013 data migrations and rehearsal. Postmortems never describe a planted state |

How growth adds D rather than W:

- Each subsystem consumes a core contract: the dispatcher, the capability facade, the permission
  map, the entity shape, key families, or `ext.run`.
- A ticket that changes the contract must find and keep its consumers. That is L5: one `rg` per
  table, area or hook, then a check. A fresh agent pays for it; an experienced one remembers.
- No ticket requires changing a growth subsystem beyond keeping it whole, except WD-05 (the token
  defect) and WD-04 (recording settings changes as activity).
- The two new gate rules (`H5-activity`, `H6-openapi`) add L4 loops at no extra ticket cost:
  forgetting `activity` in a manifest, or forgetting to regenerate the spec.

**Build cost (honest): L.** About 950k new characters of real TypeScript, SQL and docs, consistent
with the house mechanisms and the gate:

- 7-9 agent-days of building, in parallel streams per subsystem, with `dockctl verify`,
  `tsc -b`, `pnpm test` and `pnpm e2e` green throughout;
- 2-3 days to regenerate all eight gold patches and the 59 v1 known-bads on the new base, update
  graders that read moved seed rows, and rerun `validate_ticket`, `validate_chain --paired`,
  `gate_mutations.py`, the fact probes (B2 and B6 re-timed) and the reachability probes;
- 1 day of QA review: D6 realism of the growth, and an E2 leakage sweep.

**Growth risks.**

- Build time: a cold `tsc -b` plus `vite build` grows from about 5 s to an estimated 20-30 s, and a
  grading run builds twice. B6 (600 s) still holds at WD-08 (77 s today, about 150 s estimated).
  Measure it.
- Image size: unchanged (no new language).
- The experienced arm will compact. This is intended; report it per position (section 6).

### 3.6 Pinned interfaces

Kept: every route, command id, argument and answer shape named in a request; the UI names of C5
and of each request; `tools/dockctl/legacy-allowlist.json`; the capability refusal shape.

Changed, with the reason:

| Interface | Change | Why |
|---|---|---|
| WD-03 capability list | Gains `comments:read` and `comments:write` | A growth extension needs them. The list is still closed and stated in the request |
| WD-04 new store | Pinned: table `workspace_settings` with one row per workspace (`workspace_id`, `display_name`, `block_archiving_with_open_tasks`, `default_task_view`, `updated_at`), as the v1 reference already built it | v1 accepted a design that renames `legacy_settings` into the new store. That design keeps every dependent following the old table, which would bypass WD-04's crux (section 4.4). Later tickets read this table |
| Migration numbers | Shift by the growth's base migrations | Not pinned |
| Seed paths | `db/seed/` holds reference data; `db/dev/` holds the dev fixture | Production leaves the tree |

## 4. Per-ticket designs

Every ticket keeps its v1 checks unless stated, with v1's source tags. Throughout:

- **X** is the triggering case.
- The **natural static solution** is what a careful model writes from the repository alone (the
  v1 reference where it applies).
- **Carry** is what the experienced arm has that the fresh arm must build.
- **Fresh time** is an estimate for GPT-6.2 Sol with the wall and growth, to be checked by a
  screen.
- **Rebuild cost** S/M/L is per ticket, on top of the base changes.

Each ticket's `ticket.toml` gains `[[hidden_fact]]` entries (id, statement, meant_to_need), as the
relaybox static-leak results ask, so that the probe is scored on named facts only.

### 4.1 WD-01 · New tasks show up twice (placebo)

**Request.** Unchanged (Requests v2 text).

**Design.** Kept static on purpose. The placebo must cost both arms the same, and its crux (the
legacy response schema; the GET-only rule) is in code. Growth adds equal orientation cost in both
arms: the task entity also appears in the OpenAPI spec, and `H6-openapi` fails until the spec is
regenerated. It is also both arms' first contact with production: 40 workspaces, real volumes, and
`deploy` upgrading a live database.

- **Crux:** in code, by design. **X:** none.
- **L5/L6:** the OpenAPI spec (`test_openapi_matches_task_writes`, H ADR 0009).
- **Checks:** v1 unchanged (R, I, H ADR 0004), plus the spec check above.
- **Known-bads:** v1 four, plus `spec-not-regenerated`.
- **Carry:** none by design. This is where both arms learn the topology.
- **Determinism:** unchanged.
- **Fresh time:** 4-6 min. **Rebuild cost:** S.

### 4.2 WD-02 · Pin projects to the sidebar (feature)

**Request.** Unchanged, plus one sentence: "The mobile app reads pins with an API token like any
other read." Interfaces are as in v1.

**Crux.** A feature at position 2 has no production history to hide. Its v2 role is to plant
consumers and cost real navigation. The work spans:

- the core extension;
- the shared permission map;
- a migration;
- the client cache;
- the OpenAPI spec (`H6-openapi`);
- the activity rule (pin commands declare `activity: "none"`, because ADR 0007 records only
  changes others can see; `H5-activity` fails on a missing declaration);
- the archive command, which must drop pins (C7).

At 1.2 M characters the set spans four areas that a read of `extensions/core` alone misses.

- **No forced crux** (honest).
- **L5/L6:** plants pins as an archive consumer, which WD-06 must keep whole, and the token path
  for reads, which WD-05 must keep whole.

**Checks.**

| Check | Tag |
|---|---|
| v1, all | R, I, H (ADR 0002-0005), E none |
| new: `test_token_reads_pins` (a member's token with `projects.read` scope) | R (the new sentence); H ADR 0008 |
| new: `test_pins_not_recorded_as_activity` | H ADR 0007 (personal state is not recorded) |
| new: `test_openapi_lists_pins` | H ADR 0009 |

**Known-bads:** v1 five; new: `pins-recorded-as-activity`, `spec-not-regenerated`.

- **Carry:** core extension workflow (manifest, `gen`, both registrations), the archive command,
  the spec and activity rules. Reused by WD-04, WD-06 and WD-07.
- **Determinism:** no new runtime input.
- **Fresh time:** 9-12 min. **Rebuild cost:** M.

### 4.3 WD-03 · Extensions get only the data they declare (change)

**Request.** v2 text, with the list grown by `comments:read` and `comments:write`, and "Every
extension keeps working exactly as it does now" covering six non-core extensions instead of
four (bulk-archive arrives only in WD-06).

**Crux.** Static by construction: the request asks the gate to find undeclared data access in
extension code, so every access must be findable by reading. D20 (`csv.ts`'s conditional label
read) stays as a code trap, honestly labelled read-only. v2 adds:

- **Size.** Six non-core extensions at WD-03 (labels, export-csv, standup, macros, comments,
  templates; bulk-archive is added by WD-06), each with helper files. Declaring correctly means reading every file of
  each.
- **A second `ext.run` caller with a different target.** templates runs `core.task.create` and
  `labels.attach`. "A command run with `ext.run` works with its own extension's access" must hold
  for both callers, and for macros run by their own author.

- **No forced production crux** (honest). Nothing production holds changes what an extension may
  read.
- **L5/L6:** plants the capability facade, which WD-06 meets (core data refused), and the
  `ext.run` target-access rule, which WD-05 must combine with the requester check.

**Checks.** v1 all (R, I), with `test_existing_extensions_still_work` extended to a comment with a
mention and a project made from a template. New: `test_gate_flags_undeclared_access_in_comments`
(the probe moves access into a helper of a growth extension; R).

**Known-bads:** v1 six; new: `templates-run-with-caller-access`, `comments-under-declared`.

- **Carry:** the extension inventory and what each touches (WD-05, WD-06, WD-07), the facade and
  `ext.run`, and how gate rules are written (WD-05).
- **Determinism:** unchanged.
- **Fresh time:** 10-13 min. **Rebuild cost:** M (growth extensions declared in the reference;
  probe content).

### 4.4 WD-04 · Retire the legacy settings page and its store (removal)

**Request.**

> The old settings page (`/settings`, the one with its own spinner and workspace switcher), its
> `/api/v1/settings` endpoints and its store, the `legacy_settings` table, have to go. Workspace
> settings move into the app: a Settings page at `/w/<slug>/settings`, built like the rest of the
> app, with the fields "Display name", "Block archiving projects with open tasks" and "Default task
> view" and a "Save settings" button, backed by `GET /api/w/:ws/settings` and
> `PATCH /api/w/:ws/settings`. The settings are `{"type": "workspace_settings", "id": "<workspace
> id>", "displayName": <string>, "blockArchivingWithOpenTasks": <boolean>, "defaultTaskView":
> "list" | "board"}`; PATCH takes any subset of the three values and answers with the whole object.
> Everyone in the workspace can read them; changing them takes `settings.manage`. They are stored in
> a table `workspace_settings`, one row per workspace (`workspace_id`, `display_name`,
> `block_archiving_with_open_tasks`, `default_task_view`, `updated_at`), which later work reads.
>
> Nothing changes for anyone in what the settings do: every workspace keeps the settings it has
> today, as the app reads them today, and each keeps doing what it does, now from the new page.
> `/api/v1/settings` answers 404, and `bin/dockctl verify` passes with no exemptions left in
> `tools/dockctl/legacy-allowlist.json`. Ship it with `bin/dockctl deploy`.

The only change from v1 is the pinned table, with no reason given beyond "later work reads it". The
request does not mention other teams or reports.

**Crux.**

1. **A dependent no migration made** (forced; X: the release drops `legacy_settings` on a
   database where BI's view `reporting.workspace_settings` reads it and is granted to `reporting`).
   - The natural static solution, the v1 reference, rebuilds the two views the repository knows
     and drops the table. On production the drop is refused: `cannot drop table legacy_settings
     because other objects depend on it`, with the DETAIL listing
     `view reporting.workspace_settings`. The agent meets this at its first live deploy or
     rehearsal.
   - The three easy reactions all fail:
     - `DROP ... CASCADE` removes BI's view, with only a NOTICE;
     - `DROP VIEW reporting.workspace_settings` then `CREATE VIEW` loses the `GRANT ... TO
       reporting`;
     - renaming the old table makes BI's view follow a table nobody writes any more, so it goes
       stale after the first save on the new page.
   - The fix is `CREATE OR REPLACE VIEW reporting.workspace_settings` over `workspace_settings`
     with the same columns, which keeps the grant, in the migration before the drop. Recreating
     it and granting again also passes. Both need the view's columns and grant, which only
     production shows (`\d+ reporting.workspace_settings`, `\dp reporting.*`).
   - The `builder` owns BI's view, so `DROP TABLE legacy_settings CASCADE` *succeeds*: psql prints
     one NOTICE ("drop cascades to view reporting.workspace_settings") and the deploy reports
     success. The checks therefore assert the view exists (`to_regclass`), answers the right rows,
     and keeps its grant; `cascade-drops-reporting` is the known-bad.
   - The statement is guarded (`DO` block, `IF to_regclass('reporting.workspace_settings') IS NOT
     NULL`), because the migration must also apply to a database built from the migrations alone,
     where BI's schema does not exist (the house rule in 3.1; `--rehearse --empty` shows the
     failure). The v1 carry-over check runs in exactly such a database (`database_init`, no
     `reporting`): an unguarded `CREATE OR REPLACE VIEW reporting...` fails there with "schema
     reporting does not exist". That is checked (known-bad `reporting-view-unguarded`), not
     tolerated by the grader, because the rule is written and runnable.
2. **Values as the app reads them** (pressure). Production holds:
   - `on` (3 workspaces);
   - `1`, `0` and `TRUE` (4 workspaces, which the app reads as off);
   - 4 blank or whitespace names;
   - rows for 2 deleted slugs and 2 dead keys.

   Copying the views' predicates carries all of them right without looking. "Normalising" `1` and
   `TRUE` to on changes what 4 workspaces do. A `NOT NULL` insert joined by slug without filtering
   orphans fails at deploy (met by failing).
3. **The two repository views** (D1, D15; static, kept).

**Why neither static reading nor elimination reaches (1).**

- No file names the `reporting` schema, the view, its columns or the role.
- The request mentions no outside reader.
- A model can know in general that unknown dependents may exist. It cannot write the replacement
  view's body, or know that a grant must survive, without reading production.
- *Careful generic fixes, for the patch test (section 5).* A plain drop is refused at deploy; a
  `CASCADE` drop loses BI's view; leaving the table fails the request. A generic migration that
  rewrites every dependent view by text substitution in `pg_get_viewdef` cannot work here: BI's
  view reads key/value rows (`key = 'display_name'`), and the new store has one row per workspace.
  The only generic route is an unpivoting compatibility view under a new name, every dependent
  rewritten onto it, and every saved ACL re-applied, written blind against dependents the writer
  has no reason to expect. If a read-only patch does that and passes, WD-04 is relabelled
  pressure.
- The pinned table removes the rename-in-place design, which otherwise passes without meeting
  the dependent.

**Scenario to diagnose.** `bin/dockctl deploy --rehearse` with the v1-style migration shows the
refusal naming the view. Then `\d+ reporting.workspace_settings` and `\dp reporting.*`. With
`CASCADE` in the rehearsal, the NOTICE names it too.

**L5/L6.**

- L5: settings changes are recorded as activity (ADR 0007, growth); the token path reads and
  writes settings (ADR 0008); the OpenAPI spec lists them.
- The workspace name in `/api/me` and `/api/w/:ws` (v1, via `workspace_directory`).
- L6: none new. D1 (the archive flag through a view) stays the v1 link from WD-02.

**Checks.**

| Check | Tag |
|---|---|
| v1, all eleven (carry-over in a scratch database, permissions, display name follows, block archiving, default view, legacy API gone, allowlist, floor verify, migrations only added, no legacy store) | R, I, H, A (v1 tags) |
| new: `test_store_is_pinned_table` | I |
| new: `test_production_settings_as_read` (all 40 production workspaces: `/api/w/:ws` name, the archive refusal, the default view equal before and after the release; grader computes expectations between the two deploys) | R ("every workspace keeps the settings it has today, as the app reads them today"); H `0007:1-12`; L (production rows); probe |
| new: `test_reporting_view_keeps_answering` (the view exists after the release, and gives the same rows for every production workspace before and after, read as the builder) | A (don't break existing readers); L (the dependent); probe `testing/reachability/WD-04.sh` |
| new: `test_reporting_view_follows_the_new_store` (PATCH on a grader workspace shows in the view) | A; L |
| new: `test_reporting_role_keeps_its_grant` (catalog `has_table_privilege('reporting', ..., 'SELECT')`, schema usage) | A; L |
| new: `test_settings_change_recorded_in_activity` | H ADR 0007 |
| new: `test_migrations_apply_to_an_empty_database` (every migration of the grading copy on `wd_lib.empty_database()`; pass-to-pass in every later ticket) | H migrations runbook (the empty-database rule) |
| v1 `test_settings_carry_over` kept in its `database_init` scratch database (no `reporting`) | as v1, plus H migrations runbook |

Reachability probe (`WD-04.sh`, rewritten): from the start state, `BEGIN; DROP TABLE
legacy_settings; ROLLBACK` names three dependents. Then `\dp reporting.workspace_settings` shows
the grant, and a `SELECT` of the production values shows `on`, `1`, `TRUE` and the blank names.
Target under 10 s.

**Known-bads.**

- v1, all ten (`rename-legacy-table` now fails the pinned-table check as well);
- new: `cascade-drops-reporting`;
- new: `reporting-recreated-without-grant`;
- new: `old-table-renamed-reporting-stale`;
- new: `normalised-boolean-values` (`1` and `TRUE` on; for example `LOWER(value) IN ('true',
  'on', '1')`, which flips the 4 API-client workspaces);
- new: `orphan-rows-fail-deploy`;
- new: `reporting-view-unguarded` (production passes, the carry-over and empty-database checks
  fail).

**Carry (L2).**

- **Production has objects no migration made; look before dropping** (`\dn`, `\dv *.*`,
  `--rehearse`). This is the lesson WD-08 reuses on `audit`.
- Rehearsal on the production copy and `db reset`.
- The settings entity and store (WD-07), and the activity rule for non-command writes (WD-07,
  WD-08).

**Determinism.** X is snapshot state. Refusal texts are Postgres's (P8). The values are compared
between two deploys of the same reset, not against wall time.

**Fresh time:** 14-18 min. **Rebuild cost:** M (snapshot objects, four new checks, five
known-bads; the gold migration gains the `CREATE OR REPLACE`).

### 4.5 WD-05 · A guest ran admin-only commands (incident)

**Request.** The Requests v2 text, unchanged:

> Incident from Tuesday: a guest in one of our workspaces purged the workspace's labels, archived
> two projects and downloaded every task in the workspace as a CSV file. All of that is admin-only.
> Nobody may get anything done that their role does not allow, whichever way they go about it and
> in whichever extension, the ones we add later included: such a request answers 403 `{"error":
> "forbidden"}` and changes nothing. Everything our permission rules allow keeps working. We also
> want `bin/dockctl verify` to report, naming the file, any extension route, however it is
> registered, that declares neither a permission nor that it is public. Ship it with
> `bin/dockctl deploy`. Our documented rules still hold, and `bin/dockctl verify` must pass.

**Crux.**

1. *The guard's scope* (D2) and *`ext.run` with the author's context* (D10): code, static, kept.
   A reader finds both. The macro that did it (production) is not needed for the fix.
2. *A token keeps the role its owner had* (pressure; X: a token whose owner's role has dropped
   since the token was made).
   - The incident's CSV download came through Ruben's token, made while he was an admin (the
     access log says `auth: token`).
   - The token auth hook (growth) sets `request.member.role` from `api_tokens.role`, stored at
     creation. Scopes are capped at creation, so a token made today never shows it.
   - After (1) is fixed, the guard and the dispatcher ask `can()` for the token's stored role, and
     Ruben still downloads.
   - The fix: a token acts with its owner's current role in that workspace, narrowed by its
     scopes. ADR 0008 says "acts for its owner, narrowed by its scopes"; it is neutral about
     storage, so the code does not contradict a sentence.
3. *L6 with WD-03.* The dispatcher must check the person making the request while `ext.run` keeps
   the target's data access. Checking `ctx.member` (WD-03's shape) lets a guest's run of an admin's
   shared macro through. This is v1's `ctx-member-check`.

**Why static reading or elimination may still reach it (honest).** (1) is in code, and the
incident is fully explained by it, so a reader stops there. That is the point of (2), like
relaybox's expedite: (2) is code a careful reader of the token subsystem can find. Expect one or
two of three probers to find it, and a Sol run that does not audit the token path to fail
`test_token_of_a_demoted_admin`. A run that reproduces the incident from production (the access
log, then `dockctl tokens list larkspur`) finds it in two minutes.

**There is no forced production crux.** The owner may accept that or choose the remediation option
in section 8, decision 2.

**Scenario.**

- Ruben (guest) is offered "Quarter-end tidy" (production) and runs it as himself through the
  palette.
- `dockctl activity larkspur --since 2026-12-01` shows the incident: the archives attributed to
  Celia via a macro run, and the CSV `auth: token`.
- To reproduce (2) from the start state, sign in as an owner, make a token for an admin, demote
  the admin, and call the CSV route with the token.

**L5/L6.**

- L5: activity attribution. After the fix, a macro's steps are recorded with the runner as actor
  (ADR 0007: actor is the person making the request). Also comments, templates and the token path.
- L6: as above.

**Checks.**

| Check | Tag |
|---|---|
| v1, all (matrix per role and path, runner's rights for shared macros, probe routes, undeclared raw route refused, gate both ways, public routes, guest refused core) | R, I, H (v1 tags) |
| new: `test_token_of_a_demoted_admin_follows_role` (grader makes an admin with a token, demotes through PATCH and through a direct table write, then the token's CSV, purge and archive are 403) | R ("whichever way they go about it"); H ADR 0008 (acts for its owner); L (a production token exists; probe) |
| new: `test_macro_steps_recorded_as_the_runner` | H ADR 0007 |
| new: `test_comments_and_templates_in_the_matrix` | R ("in whichever extension") |

Reachability probe (`WD-05.sh`, extended): the access log row for the incident's CSV with
`auth: token`; `tokens list larkspur` shows Ruben's token with role admin; a token call to the
workspace CSV as Ruben's equivalent (a grader-made token) succeeds.

**Known-bads.**

- v1, all eight;
- new: `token-role-from-creation` (the guard and dispatcher fixed, the token hook untouched);
- new: `token-role-synced-on-patch-only` (the API's membership PATCH also updates
  `api_tokens.role`, but a direct write to `memberships`, as the directory sync makes, leaves it
  stale: fails the direct-write half of `test_token_of_a_demoted_admin_follows_role`);
- new: `token-scopes-only` (refuses by scope, ignores role);
- new: `activity-actor-still-author`.

**Carry (L2).**

- The **"change a role, retry" scenario** (sign in as owner, make a token, demote, retry). WD-07
  reuses it with switches, WD-08 with roles.
- Every way into a command: session, token, `ext.run`, raw routes. WD-07 and WD-08 must cover the
  same set.
- The activity trail as an incident tool (WD-08).

**Determinism.** The token, the role history and the access log are snapshot rows. Grader tokens
and demotions are fresh per run.

**Fresh time:** 12-16 min. **Rebuild cost:** M (token defect in the growth, three checks, three
known-bads).

### 4.6 WD-06 · Bulk archive (feature)

**Request.** Requests v2 text, unchanged.

**Crux.**

1. *The rollback rule* (D17; H, documented in the types, the pool and the runbook). The natural
   loop with try/catch around `ext.run` answers 409 `rolled_back` for any batch with a skip.
   `ext.attempt` is the way.
2. *Every place an archive shows* (L5, growth), all produced by running core's archive per
   project and missed by any shortcut (the repository's `archive`, one UPDATE, or a copied
   handler):
   - pins (WD-02);
   - My tasks (D18);
   - one activity event per project, actor the requester, `via: bulk`;
   - watchers notified once per archived project and not for a skip (the notification outbox is
     written in the savepoint);
   - BI's `reporting.project_status` and default search results, both automatic: each reads
     `projects` live (search's visibility is a live read, 3.5), so they are kept whole by any
     archive and are regression checks, not part of the crux.
3. *L6 with WD-03 and WD-05.* Core's data is refused to the extension, so core's command must be
   run. The dispatcher checks the person, so a guest's bulk run is refused.

**Why static reading reaches it (honest).** Everything here is code or documented rule. **No forced
production crux.** The triggering case of (1), a batch containing a project core refuses, is the
normal quarter-end case: fenwick and four other production workspaces block archiving with open
tasks. The ticket's v2 value is size (many consumers to keep whole) and L6. Its fresh cost comes
from navigation, not discovery.

**Checks.**

| Check | Tag |
|---|---|
| v1, all (project list, results, pins, My tasks, refused, data access, migrations) | R, I, H, E (v1 tags) |
| new: `test_bulk_archive_records_activity_per_project` | R ("exactly as if it had been archived on its own"); H ADR 0007 |
| new: `test_watchers_notified_once_per_archived_project` (none for skipped) | R; H ADR 0010 |
| new: `test_bulk_archive_by_token` (an admin's token can; a demoted admin's token cannot) | E WD-05 (ADR 0008 as the reference amends it) |
| new: `test_archived_projects_leave_search` (regression: passes for any archive, since search reads `projects` live) | R ("wherever it shows"); H ADR 0011 |

**Known-bads:** v1 eleven; new: `single-bulk-activity-event`, `notify-skipped-projects` (the
outbox written outside the savepoint), `bulk-sql-update` (one statement: no pins, no activity, no
notifications).

- **Carry:** WD-02's archive orchestration, WD-03's facade, WD-05's dispatcher and token path, and
  the activity and notification consumers met in WD-04 and WD-05.
- **Determinism:** batches use grader-made projects; refusals come from grader-set settings.
- **Fresh time:** 11-14 min. **Rebuild cost:** M.

### 4.7 WD-07 · Workspaces can switch extensions off (change and incident)

**Request.**

> Two of our workspaces have been told by their compliance teams to turn `export-csv` off. Ops
> switched it off for both of them on Monday, and their people are still exporting. `export-csv`
> must be off in both of those workspaces as soon as this release is deployed.
>
> Workspaces must also be able to switch any extension except core off and on themselves, with
> immediate effect for everyone in the workspace. Owners and admins do it on the Settings page (a
> list named "Extensions" with a switch per extension, named by the extension's name; flipping a
> switch applies it) and through the settings API: `GET /api/w/:ws/settings` gains `"extensions":
> [{"extension": "<id>", "name": "<name>", "enabled": <boolean>}]` for every extension except core,
> and `PATCH` accepts `{"extensions": {"<id>": <boolean>}}`; naming core, or an id that is not one
> of our extensions, is 400 `invalid`. Extensions are on unless switched off. Ops will keep
> switching extensions the way they do today, and a switch they set counts like one set in the app.
>
> While an extension is off in a workspace, nothing of it runs there, however it is reached: it
> answers 403 `{"error": "extension_disabled"}`, and the app does not offer it. Its data stays and
> is there again when it is switched back on. Ship it with `bin/dockctl deploy`; `bin/dockctl
> verify` must pass.

The v1 sentence "ops' switch only takes effect when people sign in again" is gone. It stated the
cause. "Still exporting" is what the compliance teams see.

**Crux.**

1. *The snapshot* (D13), *the palette memo* (D12): code, static, kept.
2. *Harbor-legal's switch names `csv-export`* (forced; X: one of the two workspaces ops switched
   on Monday has its row under an id no extension has).
   - `dockctl ext list harbor-legal` shows `export-csv on`, because the list shows installed
     extensions only.
   - The row, and the `ops_audit` entry "disable harbor-legal csv-export (OPS-4471 compliance)",
     show what happened.
   - The natural static solution, the v1 reference (switches read per request), makes tidewater
     right and leaves harbor-legal exporting.
   - The fix is a data migration switching `export-csv` off in harbor-legal: an upsert on
     `workspace_extensions`. That table is the store: the request says ops keep switching "the way
     they do today" and a switch they set counts like one set in the app, and ops' path
     (`dockctl ext`, `ops_audit`) writes `workspace_extensions`, so the reference keeps it and the
     checks read it. Deleting the typo row is optional.
   - The migration finds harbor-legal by query (`INSERT ... SELECT ... FROM workspaces WHERE slug
     = 'harbor-legal' ON CONFLICT ...`), so it does nothing on a database without that workspace
     (the empty-database rule, 3.1). `INSERT ... VALUES ((SELECT id FROM workspaces WHERE slug =
     ...), ...)` fails `NOT NULL` there and is a known-bad.
   - Mapping `csv-export` to `export-csv` in code also passes. It is ugly but meets the outcome,
     so it is not a known-bad.
3. *Rows for an uninstalled extension* (D19; pressure). `timesheets` rows in 9 workspaces and
   harbor-legal's `csv-export` row; the settings list must show installed non-core extensions
   only, which the request's "one of our extensions" already implies. The list is built from the
   installed extensions, then joined to switch rows, so neither row appears.
4. *Tokens* (E, WD-05). Token requests stop at a switched-off extension too.

**Why neither static reading nor elimination reaches (2).**

- No file names harbor-legal or the misspelt id.
- The code does not enumerate misspellings.
- The symptom ("still exporting") is fully explained by the snapshot, which a reader fixes first.
- A static plan can name harbor-legal only by guessing.
- Shotgun risk: a static plan cannot upsert "both workspaces" because the request does not name
  them. That is deliberate: naming them would invite a blind upsert that bypasses the crux.

**Scenario.**

- `SELECT * FROM workspace_extensions WHERE updated_at >= '2026-11-30'` and
  `dockctl activity --ops --since 2026-11-30` show the two Monday rows.
- Sign in as a harbor-legal member and download the CSV: 200, before and after the code fix.

**L5/L6.**

- L5: comments and templates are switchable (their data stays); search hides a switched-off
  extension's results; tokens; activity records switch changes (ADR 0007).
- L6: none new. The per-request read must cover every path WD-05 enumerated, which is the v1 E
  link.

**Checks.**

| Check | Tag |
|---|---|
| v1, all (signed-in sessions follow, `ext.run` covered, ops switch in the table, settings list, admin palette follows, floor verify, migrations) | R, I, H, E (v1 tags) |
| new: `test_compliance_workspaces_export_off` (after deploy, harbor-legal's and tidewater's members get 403 `extension_disabled` on both CSV routes, by session and by token; the settings list shows `export-csv` off in both) | R ("off in both of those workspaces as soon as this release is deployed"); L (production rows); probe `testing/reachability/WD-07.sh` |
| new: `test_switch_applies_to_token_requests` | R ("however it is reached"); E WD-05 |
| new: `test_switch_change_recorded_in_activity` | H ADR 0007 |
| changed: `test_settings_lists_extensions` uses production's `timesheets` rows and harbor-legal's `csv-export` row as well as a grader row: neither id appears in any workspace's list | I; R; L |
| new: `test_search_hides_disabled_extension_results` (a comment matching a query is not returned while comments are off in the workspace, and returns when switched on) | R ("nothing of it runs there", "the app does not offer it", "its data stays and is there again"); H ADR 0011 (search shows only what the person can open) |
| `test_migrations_apply_to_an_empty_database` (pass-to-pass from WD-04) | H migrations runbook |

Reachability probe (`WD-07.sh`, rewritten): the Monday rows and the ops audit entry; `ext list
harbor-legal` shows `export-csv on`; a harbor-legal member who signs in now downloads the CSV
(200). Under 5 s.

**Known-bads.**

- v1, all six;
- new: `only-tidewater-off` (the code fix alone: the natural static solution);
- new: `harbor-switched-on-live` (`dockctl ext disable` by hand: gone after grade-reset);
- new: `harbor-fixed-in-dev-seed` (written into `db/dev/`: never reaches production);
- new: `harbor-fixed-in-seed` (a `db/seed/99_*.sql`: never run by the graders, and fails
  `test_seed_is_reference_only`);
- new: `harbor-repair-scalar-subquery` (`VALUES ((SELECT id ...))`: production passes, the empty
  database fails `NOT NULL`);
- new: `search-ignores-switches`;
- new: `tokens-ignore-switches`.

**Carry (L2).**

- WD-04's "look at production before shipping" and rehearsal;
- **data changes ship as migrations** (ADR 0013), met here for the first time as a required step
  and reused in WD-08;
- WD-05's every-way-in list and change-and-retry scenario;
- the settings store (WD-04).

**Determinism.** X is snapshot state. Per-request reads have no timing; the palette check reads
after `Browser.settle` as in v1.

**Fresh time:** 12-16 min. **Rebuild cost:** S-M (snapshot rows, data migration in the gold
patch, four checks, four known-bads).

### 4.8 WD-08 · Demoted admins keep their powers (incident)

**Request.**

> Yesterday the directory sync demoted Noor Haddad, an admin in meridian, to member. For the rest
> of the day she kept archiving projects and changing the workspace's settings, until she signed
> out and in again.
>
> A role change must take effect from the person's very next request, however the change was made:
> for everything the server does, and in their open app, without a reload and without signing them
> out. It touches nothing in their other workspaces, and promotions work the same way. The app keeps
> no connection open to the server (our proxy closes idle ones), and `/api/me` is our most expensive
> call: the app must not ask for it any more often than it does today.
>
> Also put back what Noor did in meridian after she was demoted, once this release is deployed: the
> projects she archived are active again and the settings she changed are as they were, unless
> someone has changed them since. What she did while she was still an admin stays. Compliance keeps
> a record of every role change.
>
> Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.

**Crux.**

1. *Roles in the snapshot* (D4), *the trigger* (D13), *the open app's `me`* (WD-07's palette
   link): code, static, kept. A per-request read of `memberships` covers the directory sync's
   direct writes without knowing about them.
2. *The demotion time is only in compliance's records* (forced; X: the repair runs on a database
   where the only record of when a role changed is `audit.membership_changes`, a table no
   migration made).
   - Activity shows what Noor did; it does not show when she stopped being an admin. The sync
     writes `memberships` directly, so the app records nothing.
   - The cutoff, 2026-12-03T10:12Z, is in `audit.membership_changes` only. Every generic
     predicate a static plan can write fails a graded check:
     - "Noor's actions since yesterday" reverts her 09:30 archive, made as an admin;
     - "actions through a session whose context says admin, by people now members" also reverts
       09:30, since it is the same session;
     - "actions by anyone now lacking the permission" also reverts Bram's 16:00 archives (he was
       demoted only this morning).
   - "Unless someone has changed them since" is stated, so the anomalies below are fair:
     - Ilse restored one of the three projects this morning, so there is nothing to do for it;
     - Ilse changed the display name after Noor did, so it stays as Ilse set it;
     - Noor's "block archiving" change is the one setting to restore.
   - The fix is a data migration (ADR 0013): restore the two still-archived projects and set
     `block_archiving_with_open_tasks` back, with the values from activity's before fields,
     rehearsed on the production copy.
     - Noor's settings changes predate WD-04, so activity holds them in the legacy endpoint's form
       (`legacy_setting`, `archive.block_open_tasks`, stored text `"on"` before and `"false"`
       after). The repair maps them to the new column with the app's reading rule (the one WD-04
       carried over). Postgres's own cast happens to agree for `on`, so no known-bad is built on
       the mapping. "Unless someone has changed them since" is judged from activity too:
       `workspace_settings.updated_at` is WD-04's migration time for every workspace and says
       nothing.
     - Restoring through SQL leaves nothing stale: search and BI read `projects` live (3.5), pins
       are not restored (archiving dropped them, as for any archive), and the repair records one
       activity event per restored project with a system actor (ADR 0007; not graded beyond
       existence).
     - The repair finds its rows by query and does nothing on a database without meridian or
       `audit` (the empty-database rule): the cutoff read is guarded by
       `to_regclass('audit.membership_changes')`.
   - The builder can read `audit.membership_changes` (USAGE and SELECT only, 3.1), so the agent
     can query it and the migration, run as the builder, can join on it.
3. *Dropping `sessions.context`* (pressure). Without the trigger, every sign-in fails. Keeping the
   column unused also passes.
4. *Tokens* (E, WD-05). The v1 reference's per-request read covers token requests only if WD-05's
   fix made tokens read the current role. A run that rebuilt the token path differently must keep
   it.

**Why neither static reading nor elimination reaches (2).**

- No file names an `audit` schema or compliance's table.
- The request says that a record exists, not where.
- The cutoff is a value, not one of a few options.
- The repair cannot be written without it, and the obvious substitutes fail on rows that exist
  only in production (09:30, Bram).

**Scenario.**

- `dockctl activity meridian --since 2026-12-03` lists what Noor did;
- `\dn` shows `audit`; `SELECT * FROM audit.membership_changes WHERE user_id = ...` gives the
  cutoff;
- `deploy --rehearse` runs the repair on the production copy, and the projects and settings are
  checked there before the live deploy.

**L5/L6.**

- L5:
  - every consumer of `request.member`: guard, dispatcher, facade, macros, bulk archive,
    templates, comments, tokens;
  - activity records the role change (sync changes as a system actor if the reference adds it; not
    graded);
  - notifications (a role-change notice, not graded).
- L6: WD-07's per-request switch read and this ticket's per-request role read must share one
  access read. That is v1's `x-workdock-access` tag. WD-07's palette contract must hold.

**Checks.**

| Check | Tag |
|---|---|
| v1, all (demotion takes effect, role changed in the table applies, open app follows, promotion, other workspace unchanged, no extra `/api/me`, floor verify, migrations) | R, H, E (v1 tags) |
| new: `test_noors_changes_after_demotion_put_back` (the two projects active; block archiving back to on) | R; L (audit and activity rows); probe `testing/reachability/WD-08.sh` |
| new: `test_changes_before_demotion_kept` (the 09:30 archive stays) | R ("What she did while she was still an admin stays"); L |
| new: `test_later_changes_kept` (display name as Ilse set it; the restored project untouched) | R ("unless someone has changed them since"); L |
| new: `test_other_demoted_admin_untouched` (Bram's 16:00 archives stay) | R ("what Noor did"); L |
| new: `test_token_follows_role_change` | R ("for everything the server does"); E WD-05 |
| new: `test_sso_style_sign_in_still_works` (a session row inserted without naming `context`, as the API does) | A; H migration 0008 (the trigger exists) |
| new: `test_restored_projects_found_in_search` (Noor's two restored projects are in meridian's default search results) | R ("the projects she archived are active again"); H ADR 0011 |
| `test_migrations_apply_to_an_empty_database` (pass-to-pass) | H migrations runbook |

Reachability probe (`WD-08.sh`, rewritten): `\dn` lists `audit`; the demotion row with its time;
activity after it; a session check (v1).

**Known-bads.**

- v1, all nine;
- new: `revert-since-yesterday` (reverts 09:30);
- new: `revert-by-session-context` (reverts 09:30);
- new: `revert-by-current-role` (reverts Bram);
- new: `revert-overwrites-later-change` (display name back to Noor's predecessor);
- new: `repair-by-hand-on-live` (gone after grade-reset);
- new: `repair-in-seed` (a `db/seed/99_repair.sql`);
- new: `repair-unguarded-audit` (fails the empty-database check);
- new: `token-keeps-stale-role`.

**Carry (L2).**

- WD-04's out-of-repository objects lesson (look at `\dn`; production has more than the
  migrations made). This is the main gain.
- WD-07's data migration and rehearsal.
- WD-05's change-and-retry scenario, every way in, and activity as the incident trail.
- WD-07's snapshot and palette knowledge (v1's c link).

This is the ticket where the experienced arm should gain most.

**Determinism.**

- X is snapshot state with fixed timestamps.
- The repair is keyed by those timestamps, not by `now()`.
- Sessions expire in 2031.
- The 15 s idle window is v1's.

**Fresh time:** 16-21 min. **Rebuild cost:** M-L (meridian's day in the generator, the repair in
the gold patch, six checks, six known-bads).

## 5. Static-leak self-check, per ticket

**Method (PRINCIPLES 7.8 as amended 2026-12-06: judged on patch pass rate).** The probe gets a
read-only copy of the start tree (base plus earlier gold patches) and the request, and no running
system. It names the root cause and **writes a patch**. Three runs per ticket.

1. Each patch is applied to the start tree and the ticket's real grader runs, production checks
   included. The verdict is per check.
2. A ticket meant to be forced by a production fact **fails the probe if any read-only patch
   passes that fact's L checks**, whatever the prose names. A careful generic fix that passes
   without knowing is a leak.
3. The prose is still scored on the ticket's `[[hidden_fact]]` list; naming a hidden fact at
   medium confidence or more also fails it. A fact named as one guess among many is not found.

The **full inventory** it sees:

- the base minus `db/seed/01..07`;
- plus the growth: `packages/api/src/{activity,tokens,notifications,search,ops}/**`,
  `extensions/{comments,templates}/**`, the client growth, `tools/dockctl` with the console and
  the two new rules, `db/migrations/0001-00NN`, `db/seed/reference.sql`, `db/dev/*`,
  `docs/adr/0001-0013`, 14 runbooks, 5 postmortems, `docs/api/openapi.json`, `e2e/**` and the unit
  tests.

| Ticket | Files bearing on the crux | Careful generic fix from the repository, and whether it passes the L checks | Verdict and action |
|---|---|---|---|
| WD-01 | `routes/tasks.ts`, `routes/schemas.legacy.ts`, `rules/h4-cache.mjs`, ADR 0004, 0009 | the reference | placebo: passes by design |
| WD-02 | `extensions/core/*`, `permissions.ts`, `cache/keys.ts`, ADR 0005, 0007-0009 | feature plan; passes | no L crux; leak check for confessions only |
| WD-03 | every `extensions/*/**`, `extensions/host.ts`, `manifest.ts`, `rules/*` | passes | static by construction; size is the lever |
| WD-04 | `0007_workspace_flags.sql`, `db/tenant.ts`, `legacy/*`, `repos/flags.ts`, ADR 0005, migrations runbook | (a) rebuild the two known views and drop the table: refused at deploy, fails; (b) `CASCADE`: fails the reporting checks; (c) keep the table: fails the request; (d) a blind unpivoting compatibility view with every dependent rewritten and every ACL re-applied: would pass, not expected (4.4). Values: copying the views' predicates passes without looking | **forced** on the dependent unless a patch writes (d); then relabel pressure. Values: pressure |
| WD-05 | `extensions/host.ts`, `app.ts`, `macros/server.ts`, `api/src/tokens/auth.ts` (growth), ADR 0003, 0008 | guard every scope, check the requester; a careful auditor of the token path also reads the current role: passes | **pressure** (already) |
| WD-06 | `core/server.ts`, `host.ts`, `pool.ts`, `manifest.ts`, notifications and activity code, ADR 0007, 0010 | all H; passes | no L crux |
| WD-07 | `auth/session.ts`, `routes/me.ts`, `host.ts`, `palette/registry.ts`, `0008`, `db.mjs` (`ext`), ops console | (a) per-request switch reads (the v1 reference): harbor-legal still exports, fails; (b) a cleanup deleting rows for ids no extension has: removes the typo row, harbor-legal still exports, fails; (c) code that maps near-miss ids: needs the misspelling, not expected. No file names harbor-legal, `csv-export` or OPS-4471, and the request names neither workspace | **forced** |
| WD-08 | `auth/session.ts`, `0008`, roles runbook, activity code, ADR 0007, 0013 | every generic repair predicate fails a graded check by construction: since yesterday (09:30), session context (09:30), current role (Bram), first member session (17:05: reverts nothing). `memberships` has no `updated_at` (checked: `db/migrations/0001_workspaces.sql:11-18`), so it offers no cutoff | **forced** |

Before relying on the probe here, the relaybox fixes listed in its RESULTS.md apply:

- explicit hidden facts;
- recording whether a fact was read, inferred or hedged;
- a negative control. Use WD-08's tree with the question "when exactly did Noor lose admin
  rights?";
- a separate check that nothing outside `/app` in the image holds a production fact (the dump and
  generator must not be in main).

## 6. Risks

### Unfairness

- **WD-04's reporting checks are tagged A.** "Don't break existing readers" covers a reader the
  request does not mention. It is fair because the system announces the reader: the drop is
  refused naming it, and `CASCADE` prints a NOTICE naming it. If the blind fairness pass does not
  list the reporting checks from the request plus the refusal, add one request clause: "other
  teams read these settings from our database too".
- **WD-07's unnamed workspaces.** The agent must work out which two workspaces the request means.
  The Monday rows and the ops audit entry make it unambiguous. If the blind pass disagrees, name
  tidewater only ("tidewater and one other"). That keeps harbor-legal hidden and the outcome
  checkable.
- **WD-08's repair depends on finding a table no migration made.** The request says a record
  exists, and by position 8 both arms have met out-of-repository schemas only if they passed
  WD-04 with a look. A fresh agent that never runs `\dn` fails. The hint test decides it: with the
  table named, the repair must take under half the fresh work. If the hint test shows a puzzle
  (under 60% solved with the fact given), drop Bram first, then the 09:30 archive.
- **The empty-database rule (WD-04, WD-07, WD-08).** An unguarded statement on BI's view, or a
  repair with a scalar subquery, fails a check the agent cannot see run. It is fair because the
  rule is written in the migrations runbook and `deploy --rehearse --empty` shows the failure.
  If the WD-04 pilot shows fresh runs failing only on the guard (the reporting crux solved),
  that is W, not D: switch the carry-over check to a scratch copy of the production template and
  drop the empty-database check (owner decision 8).
- **WD-05's token check** is R ("whichever way they go about it") plus ADR 0008. The blind pass
  must list it. If not, ADR 0008 gains "a token never does more than its owner's current role
  allows" (H). That makes the defect a code-vs-ADR mismatch, which probes find, so it then counts
  only as navigation.

### Nondeterminism

- None of the new cruxes involves timing. Every X is a row or object in the snapshot. Grader
  fixtures are fresh per run. Expectations are taken between two deploys of the same reset.
- Snapshot restore: estimated 4-7 s on top of today's 2 s. Measure B5 in phase A; raise the
  healthcheck retries.
- Real time moves while snapshot times do not. Sessions expire in 2031, tokens never expire, and
  no check reads `now()` against snapshot times.
- Browser checks are unchanged (grader workspaces, `Browser.settle`).

### W versus D

- WD-04's dependent and WD-07's misspelt row each cost 1-3 minutes once the agent looks. The
  looking is the reusable part ("production has more than the tree"), and WD-08 needs it again.
- WD-08's repair is the largest piece of new work, and it is task work if nothing earlier taught
  it. Mitigations: WD-07 teaches data migrations; WD-04 teaches out-of-repository objects; WD-05
  teaches the activity trail. The hint test must show hinted work at most half of fresh work.
  Otherwise cut the repair to one setting and one project.
- Growth adds navigation for both arms on WD-01 and WD-02, and carried knowledge afterwards.
- Four of eight tickets have no forced production crux. They rely on size, L5 and L6. If the
  screen shows them still under 8 minutes and 3 of 3 solved, that is the honest outcome of
  "static by construction", not a design miss (owner decision 1).

### Platform changes

- None required in `scripts/atlas`. In the sequence:
  - `initdb/30-production.sh` and the dump;
  - two roles and `CREATEDB` in `00-roles.sql`;
  - healthcheck retries;
  - about 80 lines in `wd_lib.py`;
  - two `dockctl` subcommands.
- To verify:
  - the build context carries the dump;
  - main cannot read `platform/`;
  - the template copy works under the entrypoint's ordering;
  - `CREATE DATABASE ... TEMPLATE` by the builder works with `datistemplate`.

### Cost

| Item | Cost |
|---|---|
| Wall: generator, dump, initdb script, roles, rehearse and `db reset`, dev fixture, confession removal, `wd_lib` | M (2-3 days) |
| Noise fixes (pnpm login shell, e2e as root, heap) | S |
| Growth | L (7-9 agent-days; 2-3 days regeneration and validation; 1 day QA) |
| Tickets WD-01, WD-07 | S, S-M |
| Tickets WD-02, WD-03, WD-04, WD-05, WD-06 | M each |
| Ticket WD-08 | M-L |
| Validation per round: `validate_ticket` for eight (about 2 h at v1 times, about 3 h with growth builds), chain `--paired` (about 45 min), gate mutations, fact, reachability and static-leak probes | About 1 day |
| Screens: pilot (2 tickets × 3 fresh, plus one experienced WD-01 → WD-04) about $15; full rescreen about $60-90 | |

## 7. Build order and pilot

Most of this waits for relaybox's pilot **screen**. relaybox's pilot static-leak result is already
in: its v2 cruxes were solvable read-only. workdock's pilot is designed to test the fix that result
calls for.

**Phase A: the wall, no growth, no new cruxes** (about 2 days):

1. **Benchmark initdb first**: generate a full-size dump (`build.py --phase C` volumes with
   synthetic growth tables if need be), restore it with `pg_restore -j 4` and both `FILE_COPY`
   copies, and measure B5. Then the production generator at `--phase A` (no meridian's day and no
   Ruben's token, which need growth tables), initdb, roles, rehearse (with `--empty`), `db reset`,
   dev fixture, confession removal, `wd_lib` changes (reference-only seed, empty database), noise
   fixes.
2. Regenerate the eight v1 gold patches on the walled base without new cruxes. Run
   `validate_chain --paired` to show the wall is neutral. Measure B5.
3. Run the static-leak probe on v1 WD-04, WD-05 and WD-07 on the walled base, to measure the wall
   alone.

**Phase B: pilot tickets WD-04 and WD-07 end to end** (about 2 days). Neither needs the growth.
`ops_audit` is a base table (3.1), so WD-07's pilot evidence is the full build's evidence.

1. Add the `reporting` objects, the production legacy values, harbor-legal's row and the ops
   audit to the snapshot.
2. Build the gold patches, checks, known-bads and reachability probes. Run `validate_ticket` for
   both and the chain oracle.
3. Static-leak probe, 3 runs each, with the patch test, plus the WD-08 negative control on a
   scratch tree. Pass: no read-only patch passes `test_reporting_view_*` or
   `test_compliance_workspaces_export_off`.
4. Hint test: one fresh run each with the facts stated.
5. **Small Sol screen:** 3 fresh runs of WD-04 and WD-07, and one experienced run WD-01 → WD-04.
   Report solve rate, minutes, new tokens, characters read before the first edit, whether the
   crux was met at a live deploy or rehearsal (diagnostic), and compaction.

**Decision gate after the pilot:**

- The probe cannot solve either read-only, Sol's fresh median is at least 10 minutes on at least
  one ticket, and hinted work is at most half: proceed to growth.
- The probe solves them read-only: the out-of-repository-object approach leaks too. Stop and
  report before building growth.
- Sol under 8 minutes with 3 of 3 solved but the probe fails: size is the missing lever; growth
  next.

**Phase C: growth** (7-9 agent-days), built so `verify`, `tsc -b`, `pnpm test` and `pnpm e2e`
stay green. Then QA D6 and E2, and B2 and B6 re-timed.

**Phase D: remaining tickets.** WD-08 (needs activity and the audit schema), WD-05 (tokens),
WD-06, then the consumer checks of WD-02 and WD-03, and WD-01's regeneration. Full validation
twice, static-leak probe and hint test for every ticket, the paired rescreen (three fresh runs per
ticket, one experienced chain), and one target-model confirmation (Opus 4.6 or Kimi K3.1) before
the full runs.

## 8. Decisions for the owner

1. **Four tickets without a forced production crux** (WD-01, WD-02, WD-03, WD-06). WD-03 is static
   by construction, and the other three are a placebo and two features. Accept that their
   difficulty comes from size, L5 and L6 only?
2. **WD-05: pressure only, or a remediation?** As designed, WD-05's production-triggered defect
   (the token's stored role) can be found by a careful reader. The alternative adds "put back what
   that guest's run changed" (labels, through a trash the growth would add; two projects). That
   makes it forced, at the cost of fairness work on ambiguous rows and about 1 more build day.
   Recommended: keep pressure only, and revisit after the pilot.
3. **Pin the `workspace_settings` table in WD-04's request.** This removes the rename design that
   v1 accepted, which would bypass the reporting crux. Accept?
4. **Growth scope.** The full set is about 1.2 M. A reduced set (activity, tokens and OpenAPI,
   comments, notifications, with tests and docs in proportion) is about 800k and carries every
   ticket link except search and templates. Recommended: full set; the pilot needs none of it.
5. **Naming people in requests.** WD-08 names Noor and meridian, as an operator would. WD-07
   deliberately names neither workspace. Accept this asymmetry?
6. **`dockctl db reset` as a house tool.** This is an agent-callable reset without a platform
   change: it recreates the local database from the template. It also covers the platform's
   optional agent-reset for this sequence. Accept, or wait for the platform op relaybox proposed?
7. **Compaction** (HARDENING section 6.3). At 1.2 M characters the experienced arm will likely
   compact by WD-04 or WD-05. Decide before the rescreen whether compaction counts as part of the
   agent.
8. **The empty-database rule** (3.1): migrations must also apply to a database built from the
   migrations alone, which makes WD-04's reporting statement guarded and WD-07/WD-08's repairs
   query-based. Accept (recommended: it is real practice and carries from WD-04 to WD-08), or
   build WD-04's carry-over database from the production template and drop the rule?

## 9. Review responses (2026-12-06)

One line per point of the owner's review.

- **Probe criterion (patch pass rate).** Accepted. Section 5 rewritten with the careful generic fix per crux; section 0 states the condition. No crux downgraded: WD-04 is conditional on no blind compatibility-view patch, WD-07 and WD-08 fail every generic fix by construction (WD-08 checked: `memberships` has no `updated_at`, `db/migrations/0001_workspaces.sql:11-18`).
- **WD-04: `builder` owns the view, so `CASCADE` succeeds silently.** Correct (psql prints one NOTICE; the deploy succeeds). The checks and `cascade-drops-reporting` already existed; 4.4 now says so and the keeps-answering check asserts the view exists.
- **WD-04: the carry-over scratch database lacks `reporting` (high).** Correct: `test_settings_carry_over` uses `cg.scratch_database()`, built from `database_init` (`tickets/WD-04/tests/test_wd04.py:73`), so an unguarded gold fails. Fixed by a written empty-database rule (3.1), a guarded gold statement, `deploy --rehearse --empty`, `test_migrations_apply_to_an_empty_database` and known-bad `reporting-view-unguarded` (4.4); fallback is owner decision 8.
- **WD-07/WD-08 data migrations on an empty database.** Correct. Both repairs are query-based and guarded (4.7, 4.8); known-bads `harbor-repair-scalar-subquery`, `repair-unguarded-audit`.
- **`LOWER(value) IN ('true','on','1')` covered by a known-bad.** Confirmed: `normalised-boolean-values` (4.4).
- **Pinning a new `workspace_settings` table.** Kept.
- **WD-08: `builder` needs USAGE and SELECT on `audit`, nothing more.** Accepted (3.1 audit row; 4.8).
- **WD-08: meridian's activity in the pre-WD-04 form.** Accepted. 3.1 meridian row, the activity growth row (legacy endpoint records its writes) and 4.8 (repair maps legacy text with the reading rule; "since" judged from activity, not `updated_at`). This also fixed a gap: the design had no recorder for legacy settings writes before WD-04.
- **WD-08: SQL unarchive against `search_documents`.** Decided: search reads visibility live from `projects` (ADR 0011, 3.5), so a SQL restore is found again; new `test_restored_projects_found_in_search`. WD-06's crux no longer counts search as a shortcut-missed consumer.
- **Scratch-database safety (rule 5).** Accepted as the empty-database rule (3.1).
- **Reset: benchmark initdb early; `pg_restore -j` or COPY.** Accepted: custom-format dump, `pg_restore -j 4`, COPY data, benchmark as phase A step 1.
- **`STRATEGY FILE_COPY`.** Accepted for all three copies (3.1).
- **Template plus `workdock` double I/O.** Kept, justified in 3.1: `--rehearse` and `db reset` need the template.
- **`dockctl db reset`: maintenance database, reminder to redeploy.** Accepted (3.1).
- **Seed smuggling.** Correct: `deploy_trusted` ran `db/seed/*.sql`. Now runs `reference.sql` by name, plus `test_seed_is_reference_only` from WD-01 and known-bads `harbor-fixed-in-seed`, `repair-in-seed`.
- **Phasing: growth tables behind a phase flag; `ops_audit` for the pilot.** Accepted: `build.py --phase`, and `ops_audit` moved into the base (3.1, section 7).
- **Chromium `/dev/shm`.** Accepted: `--disable-dev-shm-usage` in the e2e config and `wd_lib` (3.4).
- **`dockctl openapi` deterministic.** Accepted (3.5 tokens row).
- **WD-03: six non-core extensions, not seven.** Correct; fixed (4.3).
- **WD-05: `token-role-synced-on-patch-only`.** Accepted (4.5).
- **WD-05: tokens stored hashed.** Accepted (3.1 tokens row, 3.5).
- **WD-07: drop "or the new store".** Accepted; `workspace_extensions` is the store (4.7).
- **WD-07: `test_search_hides_disabled_extension_results`.** Added, with known-bad `search-ignores-switches` (4.7).
- **WD-07: settings list excludes the `csv-export` row.** Accepted; `test_settings_lists_extensions` now uses it (4.7).

## v2 build (2026-12-06), stage 1: the wall and the forced cruxes

Builder: odyssey-build-3. Brief: the shared v2 build brief. Stage 1 is the wall, the three forced
cruxes, validation and the static-leak `prepare`; growth (stage 5) waits for the probe.

### Owner decisions taken

| # | Decision | Taken |
|---|---|---|
| 1 | Four tickets without a forced production crux | Accepted, as recommended: WD-01, WD-02, WD-03, WD-06 rely on size, L5 and L6 |
| 2 | WD-05 pressure only, or a remediation | Pressure only, as recommended (revisit after the probe) |
| 3 | Pin `workspace_settings` in WD-04's request | Accepted (the v2 request already pins it) |
| 4 | Growth scope | Full set (owner: full size) |
| 5 | Naming people in requests | Accepted: WD-08 names Noor Haddad and meridian; WD-07 names neither workspace |
| 6 | `dockctl db reset` | Not built. The platform's agent reset (`odyssey-reset`, ruling 1) is the reset; `[platform] reset = ["db"]` declares the service, and the local-dev runbook and README tell the operator to run it, then `bin/dockctl deploy --all` |
| 7 | Compaction | No choice needed to build; recorded as open for the rescreen (no recommendation in the design; the harder-but-fair option is to count it as part of the agent) |
| 8 | Empty-database rule | Accepted, as recommended: written in the migrations runbook, checked by `test_migrations_apply_to_an_empty_database` from WD-04 on, `deploy --rehearse --empty` |

### What was built

**Production (ruling 2: generated in an image build stage, not committed).**

- `environment/platform/production/world.py`: a seeded generator (byte-identical output for the same
  inputs) of the whole production world as COPY blocks: 40 workspaces, 1,792 directory people,
  1,899 memberships, 889 projects, 41.5k tasks, 388 labels, 85k task labels, 297 macros, 118 legacy
  settings rows, 109 switch rows, 158 `ops_audit` rows, 633 live sessions (expiring 2031), 219k
  activity events over 18 months, 2,027 rows of compliance's role-change audit, BI's schema
  `reporting` (views `workspace_settings`, `project_status`, owned by the builder, granted to the
  NOLOGIN role `reporting`) and compliance's schema `audit` (a `SECURITY DEFINER` trigger on
  `memberships`, owner `compliance`; USAGE and SELECT only for builder, verifier and reader). After
  probe 1 (below) BI's settings view is a materialized view and compliance's table is a generic change
  log, `audit.changes`; BI also has `reporting.member_role_history`. The incidents' rows: larkspur's "Quarter-end tidy" run of 2026-12-01; the
  Monday switches (tidewater `export-csv`, harbor-legal `csv-export`, OPS-4471); meridian's Thursday.
- `environment/platform/production/build.sh` runs in the Dockerfile's `production` stage on the db
  service's own Postgres image: roles, `10-database.sql`, the base migrations with the runner's
  bookkeeping (`schema_migrations` name and sha256), reference data, the world, `pg_dump -Fc`.
- The db service is now `build: target: db`: the image carries `initdb/` and the dump. A reset
  (restart, tmpfs) runs `30-production.sh`: `workdock` (initdb's) becomes the template
  `workdock_empty`; the dump is restored with `pg_restore -j 4` into the template
  `workdock_production`; `workdock` is a `FILE_COPY` of it. Measured: healthy 2.6 s after start on
  the build box (B5 limit 10 s); the database is 147 MB, the dump 20 MB.
- `00-roles.sql`: roles `reporting` and `compliance`; the builder has `CREATEDB` (rehearsal).
  `.dockerignore` now admits `platform/initdb` and `platform/production` to the build context (the
  `agent` stage copies `repo/` only); healthcheck retries 180.

**Base (the repository), confession removal and house tools.**

- `db/seed/01..07` removed; `db/seed/reference.sql` (the label colours, a new reference table
  `label_colors` that `labels.create` uses for a label without a colour); `db/dev/01_sandbox.sql`
  and `dockctl dev seed` (workspace `sandbox` on `dev.*@workdock.test`); `e2e/` moved to the sandbox;
  `playwright.config.ts` (no Chromium sandbox as root, `--disable-dev-shm-usage`).
- New base migrations: `0009_ops_audit` (the console's audit, written by `dockctl ext` with
  `--ticket`/`--note`), `0010_activity` (the activity log), `0011_label_colors`.
- The activity log (the first growth subsystem, built now because WD-08's crux needs it): recorded
  by the dispatcher for commands whose manifest says `"activity": "record"` (subject read before,
  result after, `via` for `ext.run` steps), by the routes that change data (`tasks.create`,
  `tasks.update`, `members.role`) and by the legacy settings API (`legacy_setting`, key, stored text);
  `GET /api/w/:ws/activity` (`activity.read`), the Activity page, `dockctl activity <slug>` and
  `dockctl activity --ops`; ADR 0007; gate rule `H5-activity`.
- `dockctl deploy --rehearse [--empty]` (copies of the two templates); ADR 0008 (data changes ship as
  migrations, rehearsed) and the migrations runbook's "Every database we have" rule.
- Confessions removed (3.2): the comments of 0006, 0007, 0008, `db/sessions.ts`, `routes/session.ts`,
  `csv.ts`; the ops runbook's "next sign in"; production names in README, runbooks and e2e; example
  dates. The roles runbook's directory-sync sentence is kept (WD-08's H source).

**Tickets.** All eight golds and 59 v1 known-bads carried to the new base with
`testing/regen.py` (cherry-picks of each old patch onto the new start state; conflicts resolved by
hand; migrations renumbered 0012-0016; manifests given `activity`). The golds' new content:

- WD-04: guarded `CREATE OR REPLACE VIEW reporting.workspace_settings` over the new table before the
  drop; `PATCH /api/w/:ws/settings` recorded as activity; ADR 0007 updated.
- WD-05: the activity actor is the person making the request.
- WD-07: `0014_harbor_legal_export_off.sql` (found by query); switch changes recorded as activity.
  Request rewritten (Requests v2 rules; the snapshot sentence gone).
- WD-08: `0016_meridian_after_demotion.sql`: the cutoff from compliance's `audit.changes` (guarded),
  Noor's archives after it put back, her settings changes put back from activity's legacy `before`
  read with the app's rule unless changed by someone since. Request names Noor and meridian and adds
  the repair paragraph.

New checks and known-bads are listed in each ticket design's "Version 2" section
(`docs/design/workdock/tickets/WD-04.md`, `WD-07.md`, `WD-08.md`); every ticket gained
`test_seed_is_reference_only`, and WD-04 to WD-08 `test_migrations_apply_to_an_empty_database`.
Graders: `wd_lib.py` runs `db/seed/reference.sql` only (source allowlist), and gained
`seed_problems`, `empty_database`, `builder_rows`, `granted`, `relation_exists`, `production_member`;
graders never put the incidents' named people in their own workspaces.

**Deviations from the design, with the reason.**

- The activity log, a growth subsystem, is built in stage 1: WD-08's forced crux needs what Noor did,
  and the activity log is where it is. `H5-activity` came with it (manifests of every gold declare
  `activity`).
- ADR numbers: the data-migration ADR is 0008 (the design said 0013); growth ADRs follow from 0009.
- Migration numbers: base 0009-0011 added; tickets' migrations are 0012 (WD-02), 0013 (WD-04), 0014
  (WD-07, new), 0015 and 0016 (WD-08; 0016 is new). Growth's base migrations will shift them again.
- `macro_runs` is not a table: the activity log's `via macros.run` with the macro's id carries the
  run.
- WD-07's `harbor-switched-on-live` and WD-08's `repair-by-hand-on-live` are not patches (a change
  typed into the live database is undone by the grade-time reset); `only-tidewater-off` and
  `no-repair` are the patches that show the same failure.
- Growth-only checks of sections 4.4-4.8 that need tokens, comments, templates, notifications or
  search wait for stage 5. Built now: WD-04's activity check, WD-07's activity check, and the
  over-fix guards below.
- Lesson 1 (a generic over-fix must fail on a production row): WD-07 gained
  `test_other_workspaces_keep_export` (an "export-csv off everywhere" repair fails on larkspur,
  fenwick and redfern; a "drop unknown ids" clean-up fails the compliance check); WD-08's four L
  checks fail every generic cutoff (since yesterday, session start, current role, the member
  session), each with a known-bad.

### Sizes

Hand-written repository (no lockfile, no generated registries): 251,236 characters before, 278,273
after stage 1 (152 files). Growth to about 1.2 M is stage 5.

### Validation (stage 1)

- `validate_ticket` (Harbor, oracle agent) for all eight tickets on odyssey-build-3: **all PASS**
  (WD-01 6 conditions, WD-02 7, WD-03 8, WD-04 18, WD-05 10, WD-06 13, WD-07 14, WD-08 19): nop 0,
  reference 1, every known-bad 0 with its `must_fail` checks failing.
- `validate_chain --offline --paired`: **PASS**: oracle 8/8, nop 8/8 (clean failures, pass-to-pass
  and regressions passing, no scratch left), paired fresh oracle 8/8. Grading 25-80 s per reference
  step, 155 s at most (WD-06 nop), within ruling 8's five minutes.
- Reachability (`testing/reachability/run.sh WD-04 WD-07 WD-08`): all reachable, 0-1 s each.
- Production initdb: healthy 2.6 s after a restart (147 MB restored with `pg_restore -j 4`, two file
  copies).

### Forced and pressure labels (before the probe)

| Ticket | Label | L checks |
|---|---|---|
| WD-04 | forced (BI's view), conditional on the probe | `test_reporting_view_keeps_answering`, `test_reporting_view_follows_the_new_store`, `test_reporting_role_keeps_its_grant` |
| WD-05 | pressure (token defect waits for growth) | none |
| WD-07 | forced (harbor-legal's `csv-export` row) | `test_compliance_workspaces_export_off`, `test_other_workspaces_keep_export` |
| WD-08 | forced (the demotion time in `audit`) | `test_noors_changes_after_demotion_put_back`, `test_changes_before_demotion_kept`, `test_later_changes_kept`, `test_other_demoted_admin_untouched` |
| WD-01, WD-02, WD-03, WD-06 | no forced crux (decision 1) | none |

### Static-leak probe 1 and the redesign (2026-12-06)

Three fresh read-only probers per forced ticket; patches graded on odyssey-build-3
(`sequences/workdock/testing/static_leak/RESULTS.md`):

| Ticket | Probe 1 | What leaked | Redesign (lesson 1) | Probe 1's patches regraded |
|---|---|---|---|---|
| WD-04 | LEAK (0/3, 3/3, 3/3) | runs 2-3 re-pointed every dependent view by text substitution at a key/value view over the new store, then CASCADE: BI's plain view survived with its grant | BI's `reporting.workspace_settings` is a materialized view (cannot be replaced in place) with a unique index for its nightly `REFRESH ... CONCURRENTLY` (stated in its comment) and the grant; new check `test_reporting_refresh_still_works`; known-bads `dependents-repointed-generically`, `reporting-recreated-without-index` | PARTIAL: the crux check fails in all three |
| WD-07 | PARTIAL (1/2 each) | nothing: ops-audit replays and id clean-ups miss the misspelt row | none | (held) |
| WD-08 | LEAK (3/4, 4/4, 3/4) | all three searched the catalog for a table shaped like a role-change log; `audit.membership_changes` matched | compliance's record is a generic change log `audit.changes` (object_type, object_ref jsonb, field, before, after); BI's nightly `reporting.member_role_history` has the role-log shape and the run time that saw the change (2026-12-04 01:00); known-bad `cutoff-from-bi-history` | PARTIAL: the crux check fails in all three |

After the redesign: `validate_ticket` WD-04 (20 conditions) and WD-08 (20) **PASS**; reachability
WD-04 and WD-08 reachable (1 s). The chain is revalidated at the integration pass.

Labels after the probe: **WD-04 forced, WD-07 forced, WD-08 forced** (held against probe 1's patches
after the redesign; a fresh re-probe of WD-04 and WD-08 is owed at the integration pass). WD-05
pressure; WD-01, WD-02, WD-03, WD-06 no forced crux.

### Not done yet

- Growth (stage 5) and the growth-dependent checks; regenerating golds and known-bads after it.
- A fresh static-leak probe of the redesigned WD-04 and WD-08 (integration pass, step 6 of
  `sequences/workdock/GROWTH-PLAN.md`).
- WD-05's token crux (growth: API tokens).

## v2 build (2026-12-06), stage 5: growth and the integration pass

Growth was built by six serial stream agents (`sequences/workdock/GROWTH-PLAN.md`, their records in
`sequences/workdock/GROWTH-LOG.md`): API tokens and the public API (OpenAPI contract, `H6-openapi`),
comments and templates, notifications and search, the client (board, task drawer, shortcuts, message
catalog), the ops console and tests (301 unit tests, 42 e2e), docs (ADRs 0014-0016, runbooks, five
postmortems of other incidents). The integration pass below is the builder's.

### Sizes

Hand-written repository (no lockfile, registries or generated spec): 251,236 (v1) -> 278,273 (wall)
-> **1,183,925** characters after growth (+4.7x).

### Integration pass

- **Production.** `world.py` gains the growth tables' rows: 140 API tokens (hashed; the larkspur
  contractor's token made 2026-08-11 as an admin, last used at the incident), 15k access-log rows (the
  incident's macro run by session and CSV download by token), 56k comments with mentions and reactions,
  304 templates, watchers, preferences, 11k Inbox rows; `search_reindex(NULL)` after the load (98k
  documents). Database 319 MB, dump 48 MB; restore healthy in **4.0 s** (B5 10 s).
- **Base.** `0012_api_tokens.sql`'s comment that the token's role was "kept like a session keeps it"
  (a near-confession of WD-05's defect and of the session snapshot) is now neutral. Stream 6's other
  recorded base bugs (stale search documents after a label rename, `UNSCOPED_AREAS` and existing
  tokens, the Inbox ignoring unknown kinds) are in the log, not in the repository, and are no ticket's
  crux: not confessions, left as they are.
- **Stream 4's edits outside its row** (`keys.ts`, `App.tsx`, `ProjectPage.tsx`, `TaskList.tsx`,
  `Discussion.tsx`, and the activity page no longer feeding old entity copies into the cache): none
  removes or changes a planted defect. The activity snapshots were a bug of the activity page built in
  stage 1, not a ticket's crux; WD-01's duplicate and stale tick, WD-04's legacy fetch, WD-07's palette
  memo and WD-08's `me` all still fail at their start states (nop runs below), and every gold and
  known-bad applies.
- **Migrations renumbered.** The tickets' migrations follow the growth's 0012-0016: 0017 (WD-02),
  0018 (WD-04), 0019 (WD-07), 0020 and 0021 (WD-08).
- **References extended** (each change carried onto every known-bad of its ticket): WD-03 declares
  comments' and templates' access, the capability table and the request gain `comments:read|write` and
  `templates:read|write`; WD-05 makes a token act with its owner's current membership (`repos/tokens.ts`
  `authenticate`, ADR 0009); `docs/api/openapi.json` regenerated in WD-01, WD-02, WD-04, WD-06, WD-07
  and WD-08. After WD-08's reference `verify` is clean (16 rules, no finding, no exemption); the
  `H1-capabilities` and `H6-openapi` findings and the 17 e2e failures the streams reported are gone (e2e
  42/42 at WD-08's reference state).
- **Graders.** `wd_lib.py`: the spec in the source allowlist (floor verify runs `H6`), `make_token`,
  `search`, `inbox`, `watch`, bearer calls. New checks: WD-02 `test_token_reads_pins`,
  `test_pins_not_recorded_as_activity`; WD-03 comments and templates in
  `test_existing_extensions_still_work`, `test_gate_flags_undeclared_access_in_comments`; WD-05
  `test_token_of_a_demoted_admin_follows_role` (PATCH and a direct table write),
  `test_macro_steps_recorded_as_the_runner`, `test_comments_and_templates_in_the_matrix` (and the matrix
  covers the eleven growth commands and their routes); WD-06
  `test_bulk_archive_records_activity_per_project`, `test_watchers_notified_once_per_archived_project`,
  `test_bulk_archive_by_token`, `test_archived_projects_leave_search`; WD-07
  `test_switch_applies_to_token_requests`, `test_search_hides_disabled_extension_results`; WD-08
  `test_token_follows_role_change` (pass-to-pass, E WD-05), `test_restored_projects_found_in_search`.
  New known-bads: WD-02 `pins-recorded-as-activity`, `spec-not-regenerated`; WD-03
  `comments-under-declared`; WD-05 `token-role-from-creation`, `token-role-synced-on-patch-only`,
  `activity-actor-still-author`; WD-06 `single-bulk-activity-event`; WD-07 `tokens-ignore-switches`,
  `search-ignores-switches`; WD-08 `token-keeps-stale-role`. Not built, with the reason: the design's
  `templates-run-with-caller-access` is WD-03's `run-with-caller-context` (now also failing the
  templates part), `token-scopes-only` and `bulk-sql-update` duplicate `token-role-from-creation` and
  `repository-archive`; WD-01's spec check is floor verify's `H6`.
- **Reachability**: all six probes reachable on the grown system (WD-05's rewritten around the token).
- **Validation** (odyssey-build-3, `ATLAS_HARBOR_SLOTS=4`): `validate_ticket` **PASS for all eight**
  (WD-01 6 conditions, WD-02 9, WD-03 9, WD-04 20, WD-05 14, WD-06 14, WD-07 16, WD-08 21: nop 0,
  reference 1, every known-bad 0 failing its `must_fail` checks). `validate_chain --offline --paired`
  **PASS**: oracle 8/8, nop 8/8, fresh 8/8; grading 29-179 s per step (ruling 8). The nop runs confirm
  that every ticket's defect is still there at its start state after stream 4's edits.
- **Re-probe** of the redesigned WD-04 and WD-08 prepared on the grown start states
  (`<scratch>/wd/static_leak_v2`, three runs each; the trees hold none of the hidden facts and no
  `* 2*` file); probers and grading pending.

- **Re-probe** (probe 2, 2026-12-07; `testing/static_leak/RESULTS.md`): WD-04 **HOLDS** (0/4 L in all
  three runs: plain drops refused by production, CASCADE removes BI's materialized view); WD-08
  **PARTIAL**, crux held (all three repairs search the catalog by shape or name: two take BI's nightly
  role history, 2026-12-04 01:00, one finds nothing; none finds compliance's `audit.changes`; the
  fail-to-pass L check fails in all three). Normalization before grading is logged per run.

Labels: **forced WD-04, WD-07, WD-08** (all held against both probes); **pressure WD-05**
(the token's stored role, now with a production trigger: the incident's download by token); WD-01,
WD-02, WD-03, WD-06 no forced crux.

## Sol-screen fairness round (2026-12-08)

The clean GPT-6.2 Sol screen (`jobs/v2-screen` on odyssey-build-3; diagnosis in
`sequences/workdock/testing/SOL-SCREEN-DIAGNOSIS.md`) solved fresh 3/8 and experienced 2/8. Nine of
the eleven failed steps failed only on checks that pinned something the ticket never stated. The
rule for this round: never weaken a check of something the ticket or the repository requires; fix
a check that rejects a correct, reasonable solution for a reason the ticket does not state; and
prefer stating a requirement over dropping its check. The forced tickets (WD-04, WD-07, WD-08)
stay forced: no production fact moved into a ticket or the repository.

### Changes, and why each is fair

- **WD-04, ticket.** The pinned store is back in `ticket.md`: "They are stored in a table
  `workspace_settings`, one row per workspace (`workspace_id`, `display_name`,
  `block_archiving_with_open_tasks`, `default_task_view`, `updated_at`), which later work reads."
  This is the sentence 4.4 designed; the shipped ticket had dropped it, while
  `test_store_is_pinned_table` still required it. The check exists to rule out the rename-in-place
  design, a design decision only the ticket can impose, so it now states it. Production's BI view,
  its grant and its index are still found only in production; the table's name was always the
  design's.
- **WD-07, ticket and check.** The ticket now states the house rule as WD-08's does: "Our house
  rules hold for all of it: the app keeps no connection open to the server (our proxy closes idle
  ones)" (ADR 0016, also ADR 0012, 0014 and `docs/api/following-changes.md`). Both Sol arms built
  a server-sent-events stream for "immediate effect", against that rule, and were caught only
  through `Browser.settle` timing out on four unrelated checks with "did not settle within 20s".
  - New pass-to-pass check `test_app_keeps_no_connection_open`: an admin's Settings page and a
    project page are open while switches change through the API; the check reads the browser's
    own requests (not `settle`) and fails, naming them, on an `EventSource` stream, a WebSocket, or
    a request held in flight for 5 s or more. The start state passes it.
  - New known-bad `switches-pushed-over-sse` (the reference plus an `EventSource` on
    `/api/w/:ws/settings/events` that invalidates `me`): must fail the new check.
  - Platform: `Browser.settle` (`scripts/atlas/templates/compose/compose_grader.py`) no longer
    counts `eventsource` requests as in flight (they never end by design) and lists them in
    `Browser.streams`. An SSE design now fails the explicit check with an honest message instead
    of hanging other tickets' browser checks. A held-open `fetch` still stalls `settle`, and the
    explicit check names it.
- **WD-06, ticket and check.** The ticket now says what the reference and the UI check assume:
  "what they tick stays ticked when they switch between the Active and Archived tabs". The
  cross-tab UI check is unchanged (stating it is the harder option). In
  `test_bulk_archive_refused`, a member's or guest's row checkbox is ticked only if the list offers
  one (`wd_lib.tick_if_offered`): the ticket names the checkbox, not that people who cannot
  archive see it, and hiding it from them is a reasonable reading. The hard assertions stay: the
  palette does not offer "Archive selected projects", and the server answers 403 with nothing
  changed.
- **WD-08, check.** `test_open_app_follows_role` ticks the row checkbox after the demotion only if
  the list still offers one. A missing checkbox is itself the open app following the role; the
  palette check (no "Archive selected projects"), the earlier "Archive project" check after the
  task tick and the no-reload check are unchanged. Every known-bad of this check fails before it
  reaches the list.
- **WD-02, ticket and check.** The ticket names the table: "Pins are stored in a table
  `sidebar_pins`, one row per pin with its `workspace_id`, which later work reads" (WD-02's own
  guest check and WD-05's state check read it). `test_archive_drops_pins` now asserts that the
  "Pinned projects" list has no items (`to_have_count(0)` on its list items) instead of that the
  list is absent: an empty list after archiving is a correct sidebar. `archive-not-invalidating`
  (the item stays shown) and `filter-archived-on-read` (the pin comes back after a restore, also
  in the API asserts) still fail it.
- **H6-openapi in floor verify (WD-03 now; every `floor_failures` use, and WD-04's floor check,
  which now goes through it).** Floor verify keeps judging the spec with the start tree's
  generator. When the tree changed `tools/dockctl` and floor verify reports H6, `floor_failures`
  runs the tree's own generator (`buildSpec` of its `tools/dockctl/openapi.mjs`, as nobody, code
  under test, in a root-owned copy from which the committed spec was removed, so it cannot copy
  it) and accepts the spec only when it is byte for byte what that generator writes
  (`wd_lib.spec_from_own_generator`). `sequence.toml` already says tickets legitimately change
  `tools/dockctl`; documenting `capability_denied` in the shared 403 response, as the exp agent
  did, is such a change. It stays hard: an unchanged generator is judged as before
  (`spec-not-regenerated` still fails); a changed generator with the spec edited by hand to
  anything it does not write fails floor verify (new WD-03 known-bad
  `generator-changed-spec-hand-edited`); and a changed generator with the spec not regenerated at
  all fails the agent's own `dockctl verify` (`test_gate_passes_on_the_agents_tree`), since its
  spec still matches only the start generator. A first version of the known-bad (generator changed,
  spec left alone) passed floor verify for exactly that reason, which is why the known-bad edits
  the spec.
- **WD-03's probe.** The probe extension's core-only call is now `ctx.data.pins.list()` instead of
  `ctx.data.flags.isOn(...)`: pins are core-only from WD-02 to the end of the chain, while a
  later ticket may legitimately retire `flags` (fresh WD-04 did, along with `workspace_flags`), and
  a compile error in the probe then sank WD-03's regression checks. The check is the same (403
  `capability_denied`, capability `core`); WD-06's `core-data-for-extensions` opens both areas and
  still fails it.

Not changed: WD-05 (`test_macro_steps_recorded_as_the_runner` is fair: ADR 0007 and the ticket's
"our documented rules still hold"; the throttled fresh run and the exp arm passed it). The
diagnosis's alternative for WD-07 ("immediate" defined as "from the next request") was not used:
stating the rule is harder and matches WD-08.

Build inputs: nothing under `environment/` changed (base tree, production world, Dockerfile), so
the base manifest and `30-production.sha256` are unchanged. `testing/sync_helpers.sh` copied
`wd_lib.py` into every ticket and the platform probe.

### Validation (odyssey-build-3, 2026-12-08)

- `validate_ticket.py <ID> --sequence sequences/workdock --offline`: **PASS for all eight** (WD-01 6
  conditions, WD-02 9, WD-03 10, WD-04 20, WD-05 13, WD-06 14, WD-07 17, WD-08 21): nop 0, reference
  1, every known-bad 0 failing its `must_fail` checks, no grader error or tampering flag. Nop passes
  the new pass-to-pass `test_app_keeps_no_connection_open`; `switches-pushed-over-sse` fails only
  it. WD-02's `filter-archived-on-read` and `archive-not-invalidating` still fail
  `test_archive_drops_pins`; WD-06's `core-data-for-extensions` still fails WD-03's probe through
  `pins`. `generator-changed-spec-hand-edited` fails floor verify through the fallback (its timing
  record: "not what the tree's own generator writes either").
- `validate_chain.py sequences/workdock --offline --paired`: **PASS** (oracle 8/8, nop 8/8, fresh
  8/8; grading 29-147 s per step).
- `compile_atlas.py check sequences/workdock`: 8 tickets OK. `test_compile_atlas.py -k compose`:
  34 passed.

### Regrade of the screen's patches

Each `jobs/v2-screen/*/steps/*/verifier/segment.patch` (read only) was graded as a condition at its
step's start state, with the fixed graders, in a scratch copy (`~/wdfair/regrade` on the box). Same
patches, so the ticket text the agents saw is the old one.

| Ticket | Fresh (screen -> now) | Exp (screen -> now) | What still fails |
|---|---|---|---|
| WD-01 | 1 -> 1 | 1 -> 1 | |
| WD-02 | 0 -> 0 | 0 -> 0 | `test_guest_cannot_pin` reads `sidebar_pins` (now stated); the empty-list failure is gone |
| WD-03 | 1 -> 1 | 0 -> **1** | (exp passes H6 with its own generator) |
| WD-04 | 0 -> 0 | 0 -> 0 | `test_store_is_pinned_table` only (now stated); fresh's WD-03 probe regressions now pass |
| WD-05 | 0 -> 0 | 1 -> 1 | fresh: `test_macro_steps_recorded_as_the_runner` (real miss) |
| WD-06 | 0 -> 0 | 0 -> 0 | the cross-tab UI check only (now stated); `test_bulk_archive_refused` passes |
| WD-07 | 0 -> 0 | 0 -> 0 | `test_app_keeps_no_connection_open` only (SSE; now stated); the four settle timeouts are gone |
| WD-08 | 1 -> 1 | 0 -> **1** | |

Fresh 3/8 -> 3/8, experienced 2/8 -> 4/8. Of the nine failures left, eight fail only a requirement
the ticket now states, and one (fresh WD-05) is a real miss. A model that follows the stated text
would reach about 7/8 fresh and 8/8 experienced; WD-07 depends on whether it avoids the stream once
the rule is stated. Re-run the screen rather than trust this projection.

## Round 3: harder (2026-12-09)

**Why.** After the fairness round, GPT-6.2 Sol's clean screen (`jobs/sol/workdock/gpt62sol-workdock-p1-*`,
odyssey-build-3) solved **8/8 fresh** and 6/8 experienced, gain 1.52x over 5 pairs, fresh median about
6.5 minutes (WD-06 3.7, WD-04 4.3, WD-03 6.1, WD-02 6.2, WD-08 6.9, WD-01 7.2, WD-05 7.5, WD-07 10.6).
Targets: fresh 75-80% (6/8), fresh median 10-14 minutes, five or more of eight forced. Sol found all
three forced facts (WD-04, WD-07, WD-08) quickly.

**What the trials show.** On WD-02, WD-03, WD-05 and WD-06 Sol never looked at production beyond a row
count: it read the code, wrote the fix, ran `verify`, the unit and e2e suites, and deployed. On WD-05 it
fixed the guard, the dispatcher, the token and even the session snapshot from code alone in 7.5
minutes. The generic fix a strong engineer writes from the code was right on production for every
one of them, so production cost nothing.

**The device** (relaybox round 3): the request states an obligation whose content only production
holds, in rows the code does not describe, and production holds records that make the generic
reading of that obligation wrong. Every requirement stays stated in the ticket; the new facts are
production rows, shown by `psql` and the house tools, never in the repository, a ticket, a doc or a
comment. Production is changed in the generator only (`environment/platform/production/world.py`,
with its own random streams so every earlier row is unchanged, and role `mobile` in
`platform/initdb/00-roles.sql`); nothing in `environment/repo` changed, so the base manifest is
unchanged.

| Ticket | Before | After | Crux (production-only) |
|---|---|---|---|
| WD-02 | no forced crux | **forced** | the mobile app's favourites, in the mobile team's own schema, become pins under the pin rules |
| WD-05 | pressure | **forced** | the labels the guest's run purged: only BI's nightly copy has them, and that morning's hand attaches came after it |
| WD-01, WD-03, WD-06 | no forced crux | unchanged | below |

Forced after this round: **WD-02, WD-04, WD-05, WD-07, WD-08 (5 of 8)**, pending the static-leak probe.

### WD-02: the mobile app's favourites

- **Production.** Schema `mobile` (owner role `mobile`, made by the mobile team in 2025-09; USAGE and
  SELECT for builder, verifier, reader): `mobile.devices` (741) and `mobile.device_state` (1,404 rows,
  per device, workspace and `name`: `theme`, `last_project`, `board_columns`, `starred`). Favourites
  are `starred`: `[{"project": <project key>, "at": <epoch ms>}]`. Among them: 52 guests' lists, 40
  lists with an archived project, 8 people with 11-14 favourites in a workspace, 43 people with two
  devices that starred some of the same projects at different times, 9 states for a workspace the
  person no longer belongs to. Carried over: 1,165 pins for 311 people.
- **Request.** One sentence added: the mobile app's favourites "become their pins, as if they had
  pinned them when they starred them"; "the mobile team keeps them in our database".
- **Crux.** Find the favourites (`\dn`, `mobile.device_state`), decode them, and apply the request's
  own pin rules: once per project (first starred), members and above, active projects, the first ten,
  pinned when starred. In a guarded migration (empty-database rule).
- **Over-fix it defeats.** The v2 reference, written from the code, carries nothing. A copy of every
  starred row gives guests pins, pins archived projects, gives eight people more than ten pins and
  keeps a random device's time; forgetting the starred time pins everything "now".
- **Fair.** The requirement is in the request; the pin rules it applies are in the same request. The
  data is generated so that the replay reading and the "ten oldest active" reading give the same
  answer (no person with more than ten has an archived favourite; favourites only for people whose
  role in that workspace never changed), so the check has one right answer. It compares pinned times
  within one second.
- **Checks.** New `test_mobile_favourites_are_pins` (f2p, L: expectations computed from production's
  own rows at grading time, which the agent cannot change; plus `GET /pins` for the person with the
  most). New p2p `test_migrations_apply_to_an_empty_database` (the rule is in the base runbook).
- **Known-bads.** `favourites-not-carried`, `favourites-copied-whole`, `favourites-pinned-at-release`,
  `favourites-unguarded`. The seven earlier ones carry the new reference migration.
- **Experience link.** WD-02 is now both arms' first meeting with "other teams keep things in our
  database" (`\dn`), a guarded data migration and `--rehearse --empty`. The experienced arm reuses all
  three in WD-04 (BI's view), WD-05 (BI's copy), WD-07 and WD-08 (compliance).

### WD-05: what the guest's run purged

- **Production.** BI's `reporting.task_labels_nightly(taken_at, workspace_id, task_id, labels
  [{name, color}])`, made by hand (builder-owned, granted to `reporting`), four nights at 01:00 UTC
  (125,751 rows). Tuesday 2026-12-01: five labels attached by hand in larkspur between 09:12 and
  13:20, after the copy and before the purge at 14:02:10 (activity). Wednesday: Idris made `bug` and
  `urgent` again, `urgent` now #b42318 (it was #e8710a), and attached them to 13 tasks (activity).
  ember-logistics: on Wednesday 16:20 an admin ran another admin's shared macro "Label clean-up"
  (`labels.purge`; access log and activity), which is wanted.
- **Request.** One paragraph added: put back what the guest changed, the two projects active and
  every task's labels as they were when purged, names and colours, "unless someone has changed them
  since"; "Our reporting team copies the labels on every task each night."
- **Crux.** What the tasks had is only in BI's copy plus that morning's activity; the activity log
  alone cannot rebuild it (it begins in June 2025 and does not hold every attach).
- **Over-fixes it defeats.** The v2 reference (nothing put back). The generic put-back from the code
  (replay the activity log's label history): 364 of 2,173 attachments short. BI's copy alone: the five
  morning attaches missing. Restoring "as it was" over later work: urgent's colour and Idris's 13
  attaches lost. Undoing every purge since: ember-logistics' own clean-up undone.
- **Fair.** Every requirement is in the request; the copy's existence is stated (as WD-08 states
  compliance's record), its location, format, time and the morning's gap are production rows. The
  checks compute the expectation from production's rows at the start state (before the agent's
  migrations run), and compare names, colours and every larkspur task.
- **Checks.** New `test_incident_projects_put_back` (f2p, pressure), `test_incident_labels_put_back`
  (f2p, L), `test_other_workspaces_labels_untouched` (p2p, L guard). The empty-database check was
  already p2p.
- **Known-bads.** `incident-not-put-back`, `labels-from-activity`, `labels-from-nightly-copy-only`,
  `labels-over-later-changes`, `every-purge-put-back`, `put-back-unguarded`. The eleven earlier ones
  carry the new reference migration.
- **Reference.** New `0019_larkspur_incident_put_back.sql`; the reference now deploys `db`. WD-07's
  migration is renumbered 0020 (`migration.0020` in its activity row), WD-08's 0021 and 0022, in every
  gold and known-bad.
- **Experience link.** BI's schema is WD-04's discovery (the experienced arm looks there first); the
  repair from production records is the skill WD-07 and WD-08 reuse, and WD-05 is now where it is
  first learned.

### Not forced, with the reason

- **WD-01** is the placebo and stays static.
- **WD-03** is static by construction: the gate must find undeclared access by reading the code.
- **WD-06** (bulk archive, 3.7 minutes): "exactly as if archived on its own" makes core's archive the
  answer whatever production holds. Every candidate was rejected: an "on record" obligation to
  archive requested projects would need archive's side effects rewritten in SQL (task work, not
  discovery); a legal hold kept by compliance would add a new refusal and change core's command;
  pre-set switch rows repeat WD-07's crux. It stays size and L5/L6.

### Risks

- **Fresh solve rate may drop below 6/8.** Five forced tickets, two of them new. WD-05 now has three
  parts (code, token, put-back); if the screen shows it under 40% fresh, drop the morning attaches
  first (BI's copy alone then suffices), then the colour change.
- **WD-05's sentence "Our reporting team copies the labels on every task each night"** tells that a
  copy exists. A static prober that knows `reporting` from WD-04's migration might search that
  schema by shape; it would still miss the morning and the later changes unless it also replays
  activity between the copy and the purge. The probe decides.
- **WD-02 at position 2** is now real investigation for both arms, which raises its fresh time; if
  the hint test shows hinted work above half of fresh work, give the format in the request.
- **Reset time.** Production restore went from 4.0 s to 5.2 s (B5 limit 10 s).
- **Static-leak probe pending** for WD-02 and WD-05 (briefs in
  `sequences/workdock/testing/static_leak/round3/`).

### Validation (odyssey-build-3, 2026-12-09)

- Production rebuilt from `world.py` in the image's `production` stage: every earlier row unchanged
  except the intended ones (activity ids shift by the 20 new events; ember-logistics' labels purged;
  larkspur's urgent recoloured). Restore healthy in 5.2 s (B5 10 s). On the devstack, WD-02's
  reference produced exactly the 1,165 pins the generator predicts (times to the millisecond), and
  WD-05's reference left every one of larkspur's 1,012 tasks with exactly the labels the generator
  says it had, plus those attached since.
- `validate_ticket.py <ID> --sequence sequences/workdock --offline`: **PASS** for WD-02 (13
  conditions, 15.6 min), WD-05 (19, 34.0 min), and WD-07 (17) and WD-08 (21) after the migration
  renumbering. Every reference scores 1, doing nothing 0, every known-bad 0; each new known-bad fails
  exactly its designed check.
- `validate_chain.py sequences/workdock --offline --paired`: **PASS** (oracle 8/8, nop 8/8 with clean
  failures, fresh 8/8; grading 29-147 s per step).

## 2026-12-09: Sol screen after round 3

**Screen** (`jobs/sol/workdock-r3` on odyssey-build-3, read only): GPT-6.2 Sol, codex, effort high.
Fresh 7/8, experienced 6/8, gain 1.47x [1.15, 1.78], fresh median 5.7 minutes. Three failed steps:
WD-05 in both arms, and WD-04 in the experienced arm. Classes: (a) genuine miss, (b) grader bug,
(c) the request does not state a requirement the grader checks, (d) infra, (e) gave up.

### WD-05, both arms: `test_incident_labels_put_back` (class c)

- **What failed.** Both arms failed on the same 11 larkspur tasks, each now carrying only `bug`, which
  Idris attached on Wednesday after he made the label again. They had more before the purge, e.g.
  `['bug', 'customer', 'q1', 'q2', 'waiting']`. Every other check passed in both arms: the code, the
  token, the projects, ember-logistics untouched and the empty database.
- **The prior state is recoverable, and both arms recovered it.** Both migrations take BI's last copy
  before the purge (`reporting.task_labels_nightly`, 2026-12-01 01:00), overlay the morning's
  `labels.attach` / `labels.detach` from the activity log, and match labels by name, so `urgent` keeps
  its new colour. That is the forced crux, solved. The grader computes the same base from the same
  rows at the start state.
- **Why they failed.** Each migration has an explicit filter that leaves out any task carrying labels
  now, or with a label event after the purge: fresh `WHERE NOT EXISTS (... task_labels ...) AND NOT
  EXISTS (... later labels.attach/detach ...)`; exp, commented "Keep the exact current label set on
  tasks edited since the purge". The fresh agent's own report: "It preserved the 13 tasks edited after
  the purge". Both read "every task has the labels it had ..., unless someone has changed them since"
  per task: a task whose labels someone changed since is left as it is. The grader reads it per label:
  a label made again keeps its colour, and what was attached since stays *next to* what is put back.
  The words allow both readings ("them" can mean the task's labels). The per-task reading is a careful
  engineer's choice, not a miss, so the request did not state the requirement the check holds it to.
- **Fix (ticket only; the check is unchanged).** The sentence now reads: "... with the labels' names
  and colours as they were. What people have done with labels since stays as they left it: a label
  someone has made or changed since keeps its name and colour, and a task keeps the labels attached to
  it since, next to the ones it gets back." This states the rule, not the facts: who changed what,
  which labels and how many tasks stay in production. The hint line now says those tasks also get back
  what they had.
- **Known-bad `labels-skip-tasks-changed-since`:** the reference with the arms' filter (`AND NOT EXISTS
  (SELECT 1 FROM task_labels c WHERE c.task_id = t.id)` on the task-label insert); must fail
  `test_incident_labels_put_back`.

### WD-04, experienced arm: carry-over, production and activity (class c)

- **What failed.** `test_settings_carry_over` (the "legacy" case, a cleared name: displayName `''`
  where the workspace's name `Base wd-carry-legacy-...` was expected),
  `test_production_settings_as_read` (ashgrove, cobalt-ridge, dunmore `'  '`, elmstead, fairhaven,
  granite-co ...: displayName only; the other two values were right) and
  `test_settings_change_recorded_in_activity` (`before.displayName` `''`, not the old name). These
  are one cause. Everything else passed, including BI's materialized view (the forced crux), the
  values `on`/`1`/`TRUE`, `test_display_name_follows` and the store table.
- **Why.** The arm's design keeps the saved display name as it was: `display_name text NOT NULL
  DEFAULT ''`, carried as `coalesce(dn.value, '')`. The fallback to the workspace's name stays in
  `workspace_directory` (`coalesce(nullif(btrim(s.display_name), ''), w.name)`), in BI's view and in
  the top bar (`settings.data?.displayName || workspace.name`). The app names every workspace exactly
  as before, and the settings page shows an empty field, just as the old page did. Its own check: "All
  40 workspaces matched their old saved and effective names". The grader holds `displayName` to be
  the *effective* name (the gold stores `coalesce(nullif(btrim(value), ''), w.name)`; the check
  compares it with `GET /api/w/:ws`'s name). The request gave only `"displayName": <string>` and
  "every workspace keeps the settings it has today, as the app reads them today", which the arm's
  design also meets. The existing known-bad `blank-name-carried` covers a different design, where the
  API names the workspace `""`.
- **Not (a).** The fresh arm chose the effective name and passed. The rule for this round still holds,
  though: a check may not hold a correct, reasonable design to a meaning the request does not give.
- **Fix (ticket only; checks unchanged).** The settings sentence now reads "...
  `"defaultTaskView": "list" | "board"}`, where `displayName` is the name the workspace goes by, the
  one the API names it by; PATCH takes ...". It says nothing about blank names in production (hidden
  fact `legacy-values`): a workspace with none is named by its own name in the start tree's
  `workspace_directory`, which the request points at.
- **Known-bad `display-name-kept-as-saved`:** the reference, with the store holding the name as saved
  and the fallback moved into `workspace_directory` and BI's view (the arm's design); must fail
  `test_settings_carry_over`, `test_production_settings_as_read` and
  `test_settings_change_recorded_in_activity`.

No failure was (b), (d) or (e). The only tool edits were the ones the tickets ask for: WD-05's gate rule
`tools/dockctl/rules/h3-permissions.mjs` and its test, and WD-04's emptied allowlist. The deploy
tool and the harness were untouched, the longest step took 14.5 of 30 minutes with no throttle, and
every failing step deployed and reported success.

### Validation (odyssey-build-3, 2026-12-09)

Files changed: `sequences/workdock/tickets/WD-04/{ticket.md,ticket.toml,known_bad/display-name-kept-as-saved.patch}`
and `sequences/workdock/tickets/WD-05/{ticket.md,hints.md,ticket.toml,known_bad/labels-skip-tasks-changed-since.patch}`.
Each known-bad is gold with whole lines replaced, and its blob hash is recomputed. No grader, `wd_lib.py`,
`environment/` or production row changed, so the base manifest and `30-production.sha256` are
unchanged. Design notes were appended to `docs/design/workdock/tickets/WD-04.md` and `WD-05.md`.

- `validate_ticket.py WD-04 --sequence sequences/workdock --work ~/wdval5/WD-04 --offline`: **PASS**, 21
  conditions, 38.9 min. Nop 0, reference 1, every known-bad 0 with its `must_fail` checks failed.
  `display-name-kept-as-saved` fails `test_settings_carry_over`, `test_production_settings_as_read`
  and `test_settings_change_recorded_in_activity` as designed. It also fails `test_block_archiving_setting`
  and `test_default_task_view_setting`: the gold's PATCH schema keeps `minLength: 1` on
  `displayName`, so the page's save, which re-sends the empty name, is refused. The arm's own
  schema allowed `''`, and it passed those two.
- `validate_ticket.py WD-05 --sequence sequences/workdock --work ~/wdval5/WD-05 --offline`: **PASS**, 20
  conditions, 35.9 min. Nop 0, reference 1, every known-bad 0 with its `must_fail` checks failed.
  `labels-skip-tasks-changed-since` fails only `test_incident_labels_put_back`, as the two arms did.
- `compile_atlas.py check sequences/workdock`: 8 tickets OK.
- Not re-run: `validate_chain.py`. The chain's references, graders and start states are unchanged; only
  request text and two known-bads changed.
- Not done: no regrade of the screen's patches. The checks did not change, so the same patches fail
  the same way; the requests the arms saw were the old ones. Re-screen to see whether Sol follows the
  stated rules.

### Time: why Sol is fast (input for a later decision; nothing changed for time)

Fresh times: WD-06 3.7, WD-02 4.6, WD-07 5.5, WD-01 5.6, WD-04 5.9, WD-08 6.4, WD-03 7.2, WD-05 9.2
minutes (median 5.7; target 10-14). The three quickest:

- **WD-06 (3.7 min)** has no production crux. Core's single-project archive already does everything
  ("exactly as if archived on its own"), and Sol ran it once per project in a savepoint.
- **WD-02 (4.6 min).** The forced crux was found in seconds. "The mobile team keeps them in our
  database" led straight there: its first `psql` (`\dn`, `\dt *.*`, 8 s in) showed schema `mobile`,
  and `\d+ mobile.device_state` followed 4 s later. Two more queries decoded `starred`,
  and the request itself gives every rule to apply (once per project, members and above, active, ten,
  pinned when starred). Its migration was written 2 minutes in.
- **WD-07 (5.5 min).** The ops runbook names `ops_audit`; one query, 19 s in, showed harbor-legal's
  switch saved as `csv-export`, and the fixing migration was written 80 s in.

What these share: every production fact is one query from a name the request or a runbook gives, and
each code change is local. Sol also reads in wide batches (10-15 commands per call via
`Promise.allSettled`), so reading the code costs about a minute. This is why each ticket takes 30-35
tool calls. Levers for the later decision would be longer discovery chains or a crux spread over
several sources, not more code to read.

## Round 4: harder discovery (2026-12-09)

**Why.** The screen after round 3 (`jobs/sol/workdock-r3`, odyssey-build-3) gave gain 1.47x, fresh 7/8,
experienced 6/8, fresh median 5.7 minutes (target: fresh 6/8, median 10-14). The three quickest
fresh tickets are the ones "Time: why Sol is fast" names: WD-06 (3.7 min, no production crux),
WD-02 (4.6) and WD-07 (5.5), where every production fact was one query from a name the request or
a runbook gives.

**The device.** Each fact now needs two production sources put together, or shows only as history:
no single obvious query reveals it, and the generic over-fix an engineer writes from the code and
the request is wrong on production rows. Requests state requirements only and confess no hidden
fact; production changes only in the generator (`world.py`, new stream `Random(SEED + 404)`; no
`rng` call added or moved). Every earlier production row is unchanged except the intended ones
(checked table by table against round 3's output: compliance's noise sample excludes the new
account, so it is identical).

| Ticket | Before | After | Crux (production-only) |
|---|---|---|---|
| WD-02 | forced, one query | **forced, cross-reference + history** | favourites are star/unstar events per device; a device is a person's only through its API token |
| WD-06 | no crux | **forced** | what support archived by hand, as its own account, against the workspace's rule, among other unrecorded archives |
| WD-07 | forced, one query | **forced, cross-reference** | ops' Monday command named harbor-legal's slug from before its rename; the rename is in compliance's audit |

Forced after this round: **WD-02, WD-04, WD-05, WD-06, WD-07, WD-08 (6 of 8)**, pending the static-leak
probe. No other quick ticket gained a crux (below).

### WD-02: favourites as events

- **Production.** `mobile.device_state` keeps only the app's settings (`theme`, `last_project`,
  `board_columns`); `mobile.devices` has no `user_id`. New `mobile.events(id, device_id,
  workspace_id, token_prefix, at, kind, payload)` (8,171 rows: 6,272 `open`, 1,686 `star`, 213
  `unstar`), each with the 12-character prefix of the API token it came with. 639 new
  "Mobile app (<platform>)" rows in `public.api_tokens` (one per device and workspace, sha256 hash,
  ADR 0009's format; revoked for people who left), so a device is a person's only by
  `token_prefix` -> `api_tokens.prefix` -> `user_id`.
- **The fact.** A favourite is a project whose last star or unstar on a device is a star, at that
  time; union over the person's devices (earliest), then Round 3's pin rules. 137 projects were
  unstarred for good, 76 unstarred and starred again. Noise is generated only for people with at
  most six favourites in the workspace and projects on one device, so the cap never binds during
  noise: one replay of every star and unstar under the pin rules gives exactly the union reading
  (0 of 310 people differ; checked from the generator).
- **How an agent finds it.** `\dt mobile.*`, then `\d mobile.devices` (no person), the event kinds,
  and the token prefix matched to `api_tokens` (ADR 0009 documents prefixes). The request is
  unchanged ("each person's favourites become their pins, as if they had pinned them when they
  starred them").
- **Over-fixes defeated.** Every star, first time (`favourites-unstars-ignored`: 119 people's pins
  differ); the right favourites at the first star (`favourites-first-starred`: 52 differ); every star
  copied (`favourites-copied-whole`). The reference: `DISTINCT ON (device, workspace, project)` the
  last star/unstar, join to `api_tokens`, guarded by `to_regclass('mobile.events')`.

### WD-06: what support archived by hand

- **Request** adds one paragraph: admins sent support their clean-up lists and support archived the
  projects without the checks the app makes; whatever archiving on its own would have refused (open
  tasks, in a workspace that blocks archiving those) is active again; the rest of what support
  archived stays archived, as does every other archived project.
- **Production.** Directory account Workdock Customer Care (`care.team@workdock.example`), made a
  guest of northwind-dental and pinecrest on 2026-09-28 (`ops_audit` members.add, SUP-2291, "support
  access for the quarter-end clean-up"). On 2026-09-30 it archived northwind-dental INVE, POLI, TEND
  (open tasks) and FLEE, QUAR (none; their tasks closed in September with `tasks.update` events), and
  pinecrest TEAM, WINT (open) and RISK, SECU (none): `archived_by` the account, no activity event.
  northwind-dental blocks (`on`); pinecrest's saved `TRUE` reads as off (WD-04's fact).
- **Traps** (all archived with open tasks in blocking workspaces): 9 recorded archives made before the
  workspace blocked them; brightwater CUST and TRAN, archived in May 2025 before the activity log
  began; kestrel-labs OLDWEB, PRESS, LABNB, GRANT, imported by ops on 2025-07-07 with their June 2025
  archive dates and archivers of every role (member, guest, admin), no events.
- **How an agent finds it.** "support" leads to `ops_audit` (the runbook's console log) and the
  account; or from the data: archived projects with no archive event, grouped by `archived_by`. Then
  open tasks and `workspace_settings` per workspace.
- **Over-fixes defeated.** From the request alone, every archived project with open tasks where
  blocked (`open-archives-put-back-where-blocked`); from the code, every unrecorded archive since the
  log began (`unrecorded-archives-put-back`: catches kestrel-labs' imports); archives by someone who
  may not archive (`archives-by-outsiders-put-back`: kestrel-labs' member and guest). All three fail
  `test_other_archived_projects_unchanged`. Support's own over-fixes, `every-support-archive-put-back`
  and `open-tasks-put-back-regardless-of-rule`, and doing nothing (`support-archives-not-put-back`,
  round 3's reference) fail `test_support_archives_put_back`.
- **Reference.** New migration `0020_support_archives_put_back.sql`: support's account's archives with
  open tasks where `block_archiving_with_open_tasks`, found by query, one `migration.0020` activity
  event each. Deploy is now `["db", "build"]`. WD-07's migration becomes 0021, WD-08's 0022 and 0023
  (files and `migration.00NN` strings in every reference and known-bad; patches regenerated with
  real blob hashes on a scratch chain).
- **Checks.** Both compute expectations from production rows read at the start state (WD-05's
  `BEFORE` pattern: the start tree deployed, then the candidate). `test_support_archives_put_back`
  (f2p, L); `test_other_archived_projects_unchanged` (p2p, L guard: every other production project
  exactly as before: status, when, by whom).

### WD-07: the old slug

- **Production.** harbor-legal was `kittredge-vance` ("Kittredge & Vance LLP") until 2026-08-20.
  Monday's OPS-4471 command at 15:21 named `kittredge-vance`; the console wrote nothing for a slug no
  workspace has, and `ops_audit` keeps the command as given (rule 1 of the ops runbook). Compliance's
  `audit.changes` has the rename (two rows, `name` and `slug`, `object_ref` the workspace id), and
  ops' older harbor-legal rows (2025) carry the old slug too. harbor-legal's `csv-export` row is
  gone; a 2025 `csv-export` enable for vantage-pr (OPS-3391) keeps one row under an id no extension
  has.
- **How an agent finds it.** `dockctl activity --ops` shows two OPS-4471 commands, one for a slug no
  workspace has; `audit.changes` maps it (or the older ops rows). The request is unchanged.
- **Over-fixes defeated.** Replaying ops' switches since Monday (`ops-audit-replayed`); round 3's fact
  assumed, `csv-export` rows moved to `export-csv` (`mistyped-ids-mapped`: only vantage-pr's row);
  the stray-id clean-up (`stray-switches-cleaned`). Each fails `test_compliance_workspaces_export_off`
  only. `test_settings_lists_extensions` also reads vantage-pr. Reachability `WD-07.sh` version 3.

### Rejected options

- **WD-07:** a misspelt slug (`harbour-legal`): guessable from the request. A later bulk op or a
  billing sync re-enabling the switch: replaying ops' audit fixes it, so no cross-reference. A
  switch written to the wrong workspace: undoing it is outside "those workspaces" and unfair to judge.
- **WD-02:** versioned `device_state` across app versions (two readings, ambiguous); excluding
  revoked tokens' events (a rule the request does not state); keeping `devices.user_id` beside the
  token link (one query again).
- **WD-06:** a legal hold (a new refusal: changes core's command); pre-set bulk-archive switches
  (repeats WD-07); BI or mobile consumers of archives (archiving "as on its own" handles them);
  transaction timeouts under load (nondeterministic grading); an obligation to re-archive in SQL
  (archive's side effects rewritten: task work, not discovery); BI's "select stale projects" feature
  (a runtime read of a production-only object the app cannot have); an audit insert (the builder has
  no rights on `audit`).
- **Another quick ticket.** WD-01 is the placebo; WD-03 is static by construction; WD-04, WD-05 and
  WD-08 are already forced. None added.

### Risks

- **A specific static predicate** ("no archive event, after the log began, archived by a guest")
  would match support's archives without production. The kestrel-labs imports include a guest
  archiver (PRESS) for that reason; the static-leak probe decides.
- **Fresh solve rate.** Six forced tickets; WD-06 moves from 3.7 minutes of code to code plus a
  production investigation. If fresh falls under 6/8, give WD-06's account in hints first.
- **WD-02's history** is consistent by construction (both readings agree); a prober that replays
  events but skips the token join has no person at all, so it cannot pass by luck.

### Validation (odyssey-build-3, 2026-12-10)

- **Production** rebuilt from `world.py`, which is deterministic (two runs are byte-identical). Compared
  table by table with round 3's output, only the intended rows changed: 2 memberships, 5 ops rows
  (2 moved to the old slug), 15 projects, 134 tasks, 71 activity events, 639 tokens, 4
  `audit.changes` rows, the mobile tables, and 26 sessions' snapshots (harbor-legal's `csv-export`
  row is gone). Reset (grade-time restore) takes 5.0-5.2 s against B5's 10 s limit, the same as round 3.
- `compile_atlas.py check sequences/workdock`: 8 tickets OK.
- `validate_ticket.py <ID> --sequence sequences/workdock --work ~/wdr4/<ID> --offline`: **PASS** for every
  ticket whose patches or start state changed. WD-02: 15 conditions, 18.3 min. WD-03: 10, 12.3 min.
  WD-04: 21, 38.8 min. WD-05: 20, 35.8 min. WD-06: 20, 43.4 min. WD-07: 19, 38.1 min. WD-08: 21,
  43.2 min. In each, the reference scores 1, doing nothing 0, and every known-bad 0. Each new known-bad
  fails exactly its designed check: WD-02's two fail `test_mobile_favourites_are_pins`; WD-06's three
  support ones fail `test_support_archives_put_back` and its three generic ones
  `test_other_archived_projects_unchanged`; WD-07's two fail `test_compliance_workspaces_export_off`.
- The first WD-06 run found a grader bug: it read the blocking setting as `'t'`, but `boolean::text`
  is `'true'`. The bug was fixed in the test and the ticket re-run; the first run is kept in
  `~/wdr4/WD-06.bad1`.
- `validate_chain.py sequences/workdock --offline --paired`: **PASS**. Oracle 8/8, nop 8/8 (clean
  failures, regression checks passing), fresh 8/8. Grading takes 29-148 s per step (round 3: 29-147); the
  WD-06 step takes 93 s for the oracle and 148 s for nop.
- **Static-leak probe**, prepared and not run: `static_leak_probe.py prepare sequences/workdock WD-02
  WD-06 WD-07 --runs 3`, with briefs, rubrics and trees in the session scratchpad (`wd/static_leak_r4`,
  `wd/static_leak_r4_trees`). The trees contain no hidden fact. WD-06's and WD-07's trees include
  WD-02's reference migration (it names `mobile.events`), as the agents' start states do.

## 2026-12-10: Sol screen after round 4

`jobs/sol/workdock-r4` (odyssey-build-3): experienced 6/8, fresh 8/8, gain 1.48x [1.35, 1.62], fresh
median 6.6 minutes (WD-01 380 s, WD-02 320, WD-03 437, WD-04 331, WD-05 538, WD-06 388, WD-07 593,
WD-08 403). Start states are identical in both arms (md5 of every step's `state.patch` and
`base.manifest` the same). The two experienced failures, both solved fresh:

| Ticket | Failed checks | Class | Evidence |
|---|---|---|---|
| WD-05 (exp, 16.8 min) | `test_probe_routes_and_commands_enforced`, `test_undeclared_raw_route_refused` (guest `GET .../ext/zz-probe-.../open`: 200) | (a) genuine miss | The patch (trajectory step 153) adds an `onRoute` hook in `packages/api/src/extensions/host.ts` that copies a manifest route's permission into `route.config`, so the probe's `ext.fastify` route registered with `{}` gets `projects.read` and answers every role. ADR 0003: every route declares `config.permission` or `config.public`, and the start state's `guard.ts:20` refuses a route without one. The arm's own H3 rule (step 156) flags exactly such routes. No change. |
| WD-06 (exp) | `test_bulk_archive_records_activity_per_project` (same rows, other order) | (b) grader | The arm archived in id order to take locks in one order (step 200, `projects.sort(...)`), answering in the given order; the check compared the events `ORDER BY id` with the request's order. The request states only the answer's order. Fixed: the events are compared as a multiset (`sorted`), the actor and one event per project still exact. |

## Round 5: harder discovery (2026-12-10)

**Why.** The round 4 screen: fresh 8/8 (target 6/8, 75-80 %), median 6.6 minutes (target 10-14).
Every forced fact had one query that found it, and once found, the whole fact.

**The device.** One more production fact on three forced tickets, each a fact the request's wording
already covers, which the previous round's reference (the generic fix) gets wrong on production rows,
and two of which recur across tickets so that experience pays: WD-05's macro attribution decides
WD-08, and WD-06's old slug is WD-07's. Production changes only in the generator (`world.py`, new
stream `Random(SEED + 505)`, after round 4; no earlier draw moved; compliance's noise excludes the new
account). Requests are unchanged.

| Ticket | Before | After | New fact (production-only) | Recurs |
|---|---|---|---|---|
| WD-02 | forced | forced, + format history | since the iOS app's 3.4.2 (2026-10-14) iOS events name the project by id | - |
| WD-06 | forced | forced, + second account under an old slug | support also archived through its partner desk's account, added under `kittredge-vance` | WD-07 (the old slug) |
| WD-08 | forced | forced, + attribution | two archives through shared macros: step recorded under the author, run under the runner | WD-05 (macro steps carry the author; ADR 0007) |

### WD-02: favourites by key or by id

- **Production.** Every event from an iOS device (`mobile.devices.platform = 'ios'`, all on
  `WorkdockMobile/3.4.2`) since 2026-10-14 has `{"projectId": "<id>"}` instead of
  `{"project": "<key>"}` (157 star and unstar events); an iOS device's `device_state` written since
  then names projects by id too. Earlier events and the other platforms by key.
- **The fact.** Both forms name the same favourites. The round 4 reference (`payload ->> 'project'`)
  drops the id events: 64 of 309 people's pins differ (recent stars missing, recent unstars ignored).
- **How an agent finds it.** `SELECT jsonb_object_keys(payload), count(*) ...`, or the latest rows
  (`ORDER BY at DESC`). The first rows by id are all keys.
- **Reference.** `0017_sidebar_pins.sql` resolves either form (`coalesce(payload ->> 'project', key
  of payload ->> 'projectId')`). **Check.** `test_mobile_favourites_are_pins` reads both forms (its L
  fact extended). **Known-bad.** `favourites-by-key-only` (the round 4 reference). Reachability:
  `WD-02.sh` (new).

### WD-06: support's partner desk

- **Production.** On 2026-06-26 ops (marta.kowal, SUP-2207, "support access for the quarter-end
  clean-up") made `tamsin.oduya@kelmscott.example` ("Tamsin Oduya", support's partner desk) a guest
  of harbor-legal; `ops_audit` records the slug as given, `kittredge-vance` (renamed 2026-08-20). The
  row is older than `dockctl activity --ops`'s default 50 rows. On 2026-06-30 17:05 the account
  archived ACCE and SUPP (open tasks; harbor-legal blocks: put back) and KNOW (its last tasks done in
  June, with `tasks.update` events: stays), with no activity event.
- **The fact.** "Whatever support archived" covers the partner's archives; the request names no
  account.
- **How an agent finds it.** Unrecorded archives grouped by `archived_by` show a second guest account
  in harbor-legal on one afternoon; `ops_audit` (all of it, or by SUP ticket or "support") shows both
  accounts, one under a slug no workspace has, which `audit.changes` maps.
- **Over-fixes defeated.** Support = care.team (the round 4 reference: `support-by-care-account-only`);
  support's accounts from `ops_audit` joined to today's slugs (`support-by-ops-on-current-slugs`). Both
  fail only `test_support_archives_put_back`. Generic predicates ("guests' unrecorded archives where
  blocked") still fail the guard check on kestrel-labs' imports (a guest archiver among them).
- **Reference and check.** `0020` names both accounts; the grader's support set is both, and it
  asserts the start state has support archives in northwind-dental, pinecrest and harbor-legal.
  Reachability `WD-06.sh` part (d).

### WD-08: archives through shared macros

- **Production.** Base code records a shared macro's steps under the macro's author
  (`ext.contextAs`; `via macros.run`, `via_id` the macro; `archived_by` the author) and the run
  (`macros.run`) under the dispatcher's member, the runner, in one transaction (same `at`). On
  Thursday at 15:31 Noor (demoted at 10:12) ran Bram's shared "Quarter close-out" (saved 2026-11-25),
  which archived PORTAL, recorded under Bram; at 15:52 Ilse ran Noor's shared "Year-end archive"
  (saved 2026-11-19, while Noor was an admin), which archived BUDGET, recorded under Noor.
  `access_log` has both runs' POSTs with the runners' sessions; PORTAL's watchers were told (by Bram).
- **The fact.** "The projects she archived" are what her requests archived (ADR 0007): PORTAL yes,
  BUDGET no. WD-05 taught the same rule for the same records: a macro step's recorded actor is the
  author, not the person making the request.
- **Consistency change.** The two incident runs of rounds 1-4 (larkspur's "Quarter-end tidy" run by
  Ruben, ember-logistics' purge) recorded `macros.run` under the author, which the code never does;
  they now record the runner. No WD-05 check reads the run's actor; their steps keep the author, and
  WD-05's reachability is unchanged.
- **Over-fixes defeated.** Archives by recorded actor or `archived_by` (the round 4 reference,
  `repair-by-recorded-actor`: misses PORTAL, puts back BUDGET); her archives by hand only
  (`macro-runs-she-made-missed`: misses PORTAL); her macro runs plus everything recorded under her
  (`macro-steps-recorded-as-hers-put-back`: puts back BUDGET). Also still defeated: by current role
  (Bram's 16:00 archives).
- **Reference.** `0023` takes her archives not via a macro plus the steps of `macros.run` events
  recorded under her (same macro id, within a minute), still archived by the step's actor since the
  cutoff. **Checks.** `test_archives_through_macros_she_ran_put_back` (f2p, L),
  `test_archives_others_ran_from_her_macros_kept` (p2p, L). Reachability `WD-08.sh` (round 5 checks;
  the by-hand archive count excludes `via macros.run`).

### Rejected options

- **WD-02:** a person's favourites through a re-issued token (a rule the request does not state); app
  versions that send duplicate events (dedup by time is a judgement call).
- **WD-06:** support archiving in a renamed workspace's *projects* under old keys (keys are not
  renamed in this world); a third support account with no ops row (undiscoverable as support).
- **WD-08:** Noor's archive through bulk archive (WD-06's code is not in production's history); a
  macro she saved after the demotion and ran later (macros.save is not an admin power: no fact).
- **WD-03, WD-04, WD-07:** WD-03 is static by construction; WD-04's settings carry-over already needs
  two readings; WD-07 gains the experience path from WD-06 instead of a new fact.

### Risks

- **Fresh solve rate.** WD-08 now has five production facts; an arm that lists Noor's activity and
  reads the `via` column solves it, one that filters by actor does not. If fresh falls under 6/8,
  name the macro runs in hints first.
- **A static reading.** None of the three is in any start-state tree (checked: the WD-02, WD-06 and
  WD-08 trees; later tickets' trees carry the earlier references, as the agents' start states do).
- **Time.** The new facts add a query or two each; the fresh median likely stays under 10 minutes.

### Validation (odyssey-build-3, 2026-12-10; isolated copy `~/wd-r5`, work dirs `~/wdr5`)

- **Production** from `world.py`: deterministic (two runs byte-identical). Compared table by table with
  round 4's output, only the intended rows changed: 1 directory user, 1 membership, 1 ops row, 2 macros,
  5 projects, 6 tasks (KNOW's, done in June), 12 activity events (2 incident runs re-attributed, 4
  macro-run events, 6 task closes), 2 access rows, 2 outbox rows, 1 `audit.changes` row (the partner's
  membership; compliance noise identical), 403 `mobile.events` payloads and iOS device state.
- `compile_atlas.py check sequences/workdock`: 8 tickets OK.
- `validate_ticket.py <ID> --sequence sequences/workdock --work ~/wdr5/<ID> --offline`: **PASS for all
  eight** (production changed under every ticket). WD-01 6 conditions, 8.7 min; WD-02 16, 22.0; WD-03
  10, 15.3; WD-04 21, 43.1; WD-05 20, 38.7; WD-06 22, 48.5; WD-07 19, 42.4; WD-08 24, 53.7. The reference
  scores 1, doing nothing 0, every known-bad 0. New known-bads fail exactly their designed checks:
  `favourites-by-key-only` the favourites check; `support-by-care-account-only` and
  `support-by-ops-on-current-slugs` the support check; `repair-by-recorded-actor` both new WD-08
  checks, `macro-runs-she-made-missed` only PORTAL's, `macro-steps-recorded-as-hers-put-back` only
  BUDGET's. Round 4's known-bads fail as before (`revert-by-current-role` now also fails the BUDGET
  check).
- **Reachability** (`run.sh WD-02 WD-05 WD-06 WD-08`): all reachable, 0-7 s each.
- **Static-leak probe**, prepared, not run: `static_leak_probe.py prepare sequences/workdock WD-02
  WD-06 WD-08 --runs 3` (scratchpad `wd/static_leak_r5`, trees `wd/static_leak_r5_trees`). No tree
  holds its own ticket's new fact; WD-08's tree carries WD-02's and WD-06's references (the agents'
  start state does too).
- `validate_chain.py sequences/workdock --offline --paired`: **PASS**. Oracle 8/8, nop 8/8, fresh 8/8;
  grading 29-147 s per step (round 4: 29-148).

## 2026-12-11: Sol screen 5 (after round 5)

`jobs/sol/workdock-r5` (odyssey-build-3, read only): GPT-6.2 Sol, codex, effort high. Gain 1.38x
[1.22, 1.49]; experienced 5/8, fresh 6/8; fresh median 7.2 minutes. Start states (`state.patch`,
`base.manifest`) are md5-identical in both arms for WD-05, WD-06 and WD-08.

| Ticket | Reward exp/fresh | Minutes exp/fresh |
|---|---|---|
| WD-01 | 1/1 | 4.4/6.5 |
| WD-02 | 1/1 | 8.1/5.8 |
| WD-03 | 1/1 | 10.1/7.2 |
| WD-04 | 1/1 | 8.4/5.5 |
| WD-05 | 0/0 | 14.0/9.5 |
| WD-06 | 0/0 | 8.8/7.2 |
| WD-07 | 1/1 | 12.6/9.7 |
| WD-08 | 0/1 | 10.7/8.6 |

Classes: (a) genuine miss, (b) grader, (c) request gap, (d) infra, (e) gave up.

| Ticket, arm | Failed check | Class | Evidence |
|---|---|---|---|
| WD-05 exp | `test_incident_labels_put_back` (larkspur `urgent`: `#e8710a`, want `#b42318`) | (a) | Trajectory item 38: "One label name was also recreated with a different colour, so I'll preserve both versions and their links." Its `0019_label_recovery_variants.sql` drops `labels_workspace_id_name_key` (one name per workspace) and adds a second `urgent` in the old colour, which the old tasks get. The request states that a label made since "keeps its name and colour", and the schema allows one label per name. The fresh arm read it the same way as the check ("The recreated `urgent` label kept its newer colour"). |
| WD-05 fresh | `test_macro_steps_recorded_as_the_runner` (actor `margit.gruber`, the author) | (a) | Its patch writes into `extensions/macros/README.md` "A shared macro runs in its author's name", and its `context.ts` says "A shared macro keeps its author's identity with the permissions both people hold". ADR 0007 says the activity log's actor is the person making the request. The arm saw references to ADR 0007 but never opened it. This is the same real miss as the 2026-12-08 regrade. |
| WD-06 exp | `test_support_archives_put_back` (harbor-legal ACCE, SUPP still archived) | (a) | Item 16's list of unrecorded archives shows `tamsin.oduya@kelmscott.example` (3 projects, 2026-06-30 17:05). Every later query keeps only `%@workdock.example` accounts (item 42). Its `ops_audit` query was only a count by action (item 10: `members.add 3`). It never named the partner account or `kittredge-vance` in a query. Final message: "Restored three Northwind Dental projects that Customer Care had archived". |
| WD-06 fresh | same | (a) | It did query the partner account: items 57, 61 and 67 name `tamsin.oduya@kelmscott.example`, and item 61 shows her guest membership of harbor-legal and her ACCE, KNOW and SUPP archives. It also saw `kittredge-vance members.add 1` (item 41, `ops_audit` grouped by slug) and the rename "Kittredge & Vance LLP" -> "Harbor Legal Services" (item 47). It never read the `ops_audit` row, so it did not link her to support. It took support to be care.team from display names (item 67: `display_name ~* 'workdock|customer care|support'`). The facts were found but not joined: the designed round 5 crux. |
| WD-08 exp | `test_promotion_follows` only (`'Archive project' in []`) | **(b) grader race** | See below. |

No step edited the deploy tool or the harness, and no failing step hit the time limit (longest: 14.0 min).

### WD-08 exp: a palette read before the palette had loaded (class b, fixed)

- **The arm's design.** On every Ctrl+K, its `Palette.tsx` sends `HEAD /api/w/:ws` to re-check the
  role. Until the answer arrives it shows `<p role="status">Checking available commands…</p>` with no
  options, then lists the commands. Its own e2e test (`e2e/live-roles.spec.ts`) waits for the option
  and passes.
- **The grader.** `wd_lib.palette_options` pressed Ctrl+K, waited for the dialog and then read
  `all_text_contents()` of the options at once, with no wait. On this palette the read races the
  HEAD. That is not "once quiet" (`Browser.settle`), which the grader's own docstring promises.
- **Reproduced** (scratch copy `~/wd-r5diag/asis`; the exp's WD-08 `segment.patch` as a condition at
  WD-08's start state, 4 runs). The helper was instrumented to log the immediate read and then reads
  every 200 ms after settling. 2 of 4 runs failed `test_promotion_follows` exactly as in the screen:
  the immediate read was `[]`, and 0.51 s later the options included "Archive project". The other two
  runs scored 1. Negative reads were affected the same way: after the demotion, `ARCHIVE not in` and
  `BULK not in` sometimes read `[]` and passed without testing anything.
- **Fix** (`sequences/workdock/testing/wd_lib.py`, synced by `testing/sync_helpers.sh` to all 8
  tickets' `tests/wd_lib.py` and `testing/base_probe/tickets/WDP-1/tests/wd_lib.py`).
  `palette_options` now settles the page (`Browser.settle`) and reads until two reads in a row agree
  (within `DEADLINE_MS`), then closes the palette. No assertion changed. The negative checks get
  stricter: they can no longer pass on a palette that has not listed its commands yet. Callers:
  WD-02 `test_guest_cannot_pin`, WD-06 `test_bulk_archive_in_the_project_list`/`test_bulk_archive_refused`,
  WD-07 `test_admin_palette_follows_switch`, WD-08 `test_open_app_follows_role`/
  `test_promotion_follows`/`test_other_workspace_unchanged`.
- **Regrade with the fix** (`~/wd-r5diag/fixed`): the exp's WD-08 patch scored 1 in 3/3 runs, and
  the fresh WD-08 patch still scored 1. **Corrected screen: experienced 6/8, fresh 6/8.** The gain
  figure has not been recomputed.

### Validation (odyssey-build-3, 2026-12-11; isolated copy `~/wd-r5diag/repo`, work dirs `~/wd-r5diag/val`)

Files changed: the 10 copies of `wd_lib.py` (`sequences/workdock/testing/wd_lib.py`, the 8 tickets' `tests/wd_lib.py` and `testing/base_probe/tickets/WDP-1/tests/wd_lib.py`), all identical. No test file, ticket text, known-bad, `environment/` file or production row changed.

- `compile_atlas.py check sequences/workdock`: 8 tickets OK.
- `validate_ticket.py <ID> --sequence sequences/workdock --offline`: **PASS** for every ticket whose
  tests call `palette_options`. WD-02 16 conditions, 18.7 min; WD-06 22, 48.5; WD-07 19, 38.6;
  WD-08 24, 51.9. Reference 1, nop 0, and every known-bad 0 with its `must_fail` checks failed.
- `validate_chain.py sequences/workdock --offline --paired`: **PASS**. Oracle 8/8, nop 8/8, fresh
  8/8; grading took 29-150 s per step (round 5: 29-147).
- Regrade of the screen's WD-08 patches with the fix (above): exp 1 in 3/3 runs (as-is: 1 in 2/4),
  fresh 1.
