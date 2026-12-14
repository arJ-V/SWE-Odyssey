# workdock growth plan (serial streams)

Target: `environment/repo` from 278k (after the v2 wall) to about **1.2 M characters** of hand-written
TypeScript, SQL, tests and prose, excluding `pnpm-lock.yaml`, `registry.gen.ts` files and the generated
`docs/api/openapi.json` (design: `docs/design/workdock/HARDENING-V2.md`, sections 3.5 and 4). Built by **six
stream agents run one at a time**, in the order below, each about 150k, then one **integration pass** by the
builder. Every stream logs to `sequences/workdock/GROWTH-LOG.md`.

Measure: `find sequences/workdock/environment/repo -type f ! -name pnpm-lock.yaml ! -name registry.gen.ts
! -name openapi.json ! -path '*/node_modules/*' -print0 | xargs -0 cat | wc -c`.

## Ground rules for every stream

- **Real, interlocked, not filler** (D6). Every file is used, called, tested or cited. No padding, no
  copies of a subsystem with names changed. Each subsystem consumes a core contract (the dispatcher, the
  data API in `extensions/context.ts`, the permission map, the entity shape, the cache families, `ext.run`,
  the activity log) and so becomes a consumer a ticket must keep whole.
- **House rules hold at every commit:** `bin/dockctl verify` clean (H1-H5, and H6 once stream 1 adds it),
  `tsc -b` and `vite build` green, every server command declares `activity`, every route declares a
  permission, entities carry `type` and `id`, data access by ownership (`// owns:`), errors from
  `packages/shared/src/errors.ts`, client reads through `useQuery(keys...)`.
- **No confessions, no planted state.** Nothing describes production. Forbidden strings (the L facts and
  the incidents): `reporting`, `audit.` (as a schema), `membership_changes`, `compliance`, `csv-export`,
  `OPS-44`, `harbor-legal`, `meridian`, `noor`, `bram`, `ilse`, `ruben`, `celia`, `Quarter-end tidy`,
  `timesheets`, `2026-11-30`, `2026-12-0`, `10:12`, `directory-sync` (as a value), `first version`,
  `sign in again`, `SSO gateway`. The new subsystem is called **activity**, never "audit". Postmortems
  describe *other* incidents only. Example data uses the `sandbox` workspace and `dev.*@workdock.test`.
- **Do not touch what the tickets change** unless your row says so. Golds must keep applying: after your
  change, every `tickets/WD-0N/gold.patch` applies to its start state (the loop in GROWTH-LOG.md's first
  entry; `git apply --check`, golds in order). If one cannot, stop and log it; do not edit golds. The
  sensitive files: `packages/api/src/extensions/{host,context}.ts`, `auth/{session,guard}.ts`,
  `db/sessions.ts`, `routes/{tasks,me,session,members}.ts`, `legacy/`, `repos/{projects,extensions,flags}.ts`,
  `extensions/{core,labels,macros,standup,export-csv}/`, `packages/shared/src/{manifest,permissions,errors,index}.ts`,
  `packages/client/src/{App,router}.tsx`, `views/{TopBar,Sidebar,ProjectPage,ProjectList}.tsx`,
  `palette/{registry,Palette,context}.ts*`, `cache/keys.ts`, `api/http.ts`, `tools/dockctl/rules/*`,
  `tools/dockctl/legacy-allowlist.json`, `db/migrations/0001-0011`. Where your row must extend one of these
  (an index export, a key family, a permission, a nav link, a dispatcher hook), add lines in one small
  block away from the golds' hunks and check the golds still apply.
- **No settings page at the base.** `/w/<slug>/settings` and `GET|PATCH /api/w/:ws/settings` are WD-04's;
  `workspace_settings` is WD-04's table; `bulk-archive` is WD-06's; pins are WD-02's; capabilities are
  WD-03's. Nothing at the base may pre-empt them.
- **Base migrations** go after `0011` (`0012_api_tokens.sql`, ...), in stream order. The tickets'
  migrations (now 0012-0016) are renumbered by the integration pass; golds still apply because their
  files are new.
- **No new dependencies.** `package.json` and `pnpm-lock.yaml` are the platform team's and the image's
  pnpm store matches the lockfile. Unit tests use `node:test` and `node:assert` on the built output
  (`node --test packages/*/dist/**/*.test.js`), e2e uses the existing `@playwright/test`.
- **Budgets** (ruling 8): base `deploy --all` on devstack at most 120 s; a grade at most 300 s (cold
  `tsc -b` plus `vite build` at most 90 s at WD-08); production restore at most 10 s (production rows for
  growth tables are the integration pass's). A stream that would exceed a budget stops and logs it.
- **Box:** odyssey-build-3, `~/SWE-Odyssey`. rsync `sequences/workdock/` (and nothing else) before running
  anything. No model API calls, no git commits, no keys on disk, no self-matching `pgrep -f` wait loops.

## Streams, in build order

| # | Stream | Size | Owns (may create or edit) | Interlocks it plants | Done when |
|---|---|---|---|---|---|
| 1 | **API tokens and the public API** | 150k | `db/migrations/0012_api_tokens.sql`; `packages/api/src/tokens/` (hashing `wdp_` bearers as sha256 `token_hash`, display prefix, scopes as a subset of permissions, the auth hook that sets `request.member` for `Authorization: Bearer`), `routes/tokens.ts`, `repos/tokens.ts`; `packages/shared/src/schemas/token.ts`; the Tokens page (`views/TokensPage.tsx`); `tools/dockctl/openapi.mjs` (`dockctl openapi`, deterministic: sorted keys, no times, hosts or paths) writing `docs/api/openapi.json`; gate rule `tools/dockctl/rules/h6-openapi.mjs` (committed spec matches routes and schemas); `docs/adr/0009-api-tokens.md`, `0010-public-api.md`; `docs/api/guide.md` | WD-05's pressure defect: the hook takes the role stored on the token at creation (`api_tokens.role`), ADR 0009 says only "acts for its owner, narrowed by its scopes". WD-01, WD-02, WD-04: the spec must be regenerated when a route or entity changes (H6). WD-07, WD-08: token requests go through the same access read | a member's token reads, an admin's token archives, verify (H1-H6) clean, `dockctl openapi` stable across two runs; every gold applies; log |
| 2 | **Comments and templates** (two non-core extensions) | 150k | `extensions/comments/` (task discussion, mentions, the task-drawer panel), `extensions/templates/` (new project from a template, tasks through `ext.run('core.task.create')` and `labels.attach`); migrations `0013_comments.sql`, `0014_project_templates.sql`; repos `comments.ts`, `templates.ts` and their data-API areas (`ctx.data.comments`, `ctx.data.templates`, added in one block of `context.ts` and `manifest.ts`'s `DataApi`); client panels; `docs/adr/0011-comments-and-templates.md` | WD-03: two more extensions to declare (`comments:read`, `comments:write`, `templates:read` and `templates:write` join the request's list in integration), a second `ext.run` caller with a different target. WD-05: their commands and routes in the matrix. WD-07: switchable, data kept | both extensions in `dockctl routes`, verify clean, every gold applies (context.ts and manifest.ts hunks checked); log |
| 3 | **Notifications and search** (core areas) | 150k | `notification_outbox` written in the command's transaction by a dispatcher hook (one block in `host.ts`'s `execute`, coordinated with WD-03/05/06 hunks), `dockctl worker` sending the daily digest to a mail-sink file, the in-app panel; `search_documents` kept by the dispatcher from each command's changed entities, visibility read live from the entity tables at query time, the palette's "Search..." provider; migrations `0015_notifications.sql`, `0016_search.sql`; `docs/adr/0012-notifications.md`, `0013-search.md` | WD-06: watchers notified once per archived project, none for a skip (outbox in the savepoint). WD-07: results of a switched-off extension hidden. WD-08: restored projects found again (search reads `projects` live) | worker run once on devstack; search finds a task and hides an archived project; verify clean; every gold applies; log |
| 4 | **Client** | 140k | `views/BoardView.tsx` (drag and drop between `open` and `done`), `views/TaskDrawer.tsx`, keyboard shortcuts (`src/shortcuts/`), `src/i18n/` message catalog (English), `views/ActivityPage.tsx` filters, empty and error states, `styles.css` (new rules only); UI contract rows in `docs/architecture.md` (new rows only) | WD-01: the task entity everywhere (board and drawer patch through the cache). WD-04: the board honours the default view. WD-06: selection beside the board. WD-08: the palette and `me` | `vite build` green; e2e smoke on the sandbox; every gold applies; log |
| 5 | **Ops console and tests** | 200k | `tools/dockctl/{workspaces,members,sessions,tokens}.mjs` (read-only views and the writes ops make, each write in `ops_audit`), `docs/runbooks/ops-console.md`; unit tests `packages/*/src/**/*.test.ts` (node:test; repos against a scratch database via `PGDATABASE`, the permission map, the manifest schema, the cache store, `when` expressions, the gate rules on fixtures under `tools/dockctl/test/`); 30 Playwright specs in `e2e/` on the sandbox; `package.json` scripts only if no dependency changes | Every console write recorded (WD-07's ops path stays the store); tests green at the base and documented as "run before you ship" (both arms may run them) | `node --test` green; `pnpm e2e` green on devstack (about 90 s); every gold applies; log |
| 6 | **Docs** | 160k | `docs/adr/0014-0016` (rate limits, entity versioning, client caching beyond ADR 0004), `docs/runbooks/` new files (release, on-call, incident review, adding a token scope, data migrations by example on the sandbox), `docs/postmortems/` (five other incidents: a migration lock timeout, a cache stampede, a webhook retry storm, an expired TLS certificate, a mistyped permission in a manifest), `docs/api/` guides, `docs/architecture.md` (new sections after the existing ones), a glossary | Docs cite real files; runbooks state rules, not step lists for a ticket; none states a live value or a planted defect; ADR numbers 0007-0013 are taken | file references exist; forbidden-string scan clean; log |

Sizes are targets: 150k ± 25k per stream (streams 5 and 6 larger). Production rows for the growth tables
(140 tokens including the larkspur contractor's admin token, comments, templates, notifications, search
documents) are generated by the integration pass in `environment/platform/production/world.py`, which no
stream touches.

## Stream-agent brief (paste for each stream; fill in N and its row)

> You are growth stream **N** of workdock (`sequences/workdock/`), building real repository content to the
> plan in `sequences/workdock/GROWTH-PLAN.md`. Read, before writing anything: the plan (all of it),
> `sequences/workdock/GROWTH-LOG.md` (earlier streams, their hand-off notes), `docs/design/workdock/HARDENING-V2.md`
> sections 2, 3.5 and 4 and its "v2 build" section, `environment/repo/docs/architecture.md`, ADRs 0001-0008,
> and the files your stream extends.
>
> Your row: **<paste the stream's row>**. Stay inside the paths you own; the ground rules bind.
>
> Work loop: write in `sequences/workdock/environment/repo/`; after each coherent piece, rsync the sequence to
> odyssey-build-3 and check it there:
> 1. build and gate in a throwaway container: `docker run --rm -v ~/wdb/sN:/w -w /w atlasdev-workdock-main
>    bash -c 'pnpm install --offline --frozen-lockfile && node_modules/.bin/tsc -b && packages/client/node_modules/.bin/vite build --config packages/client/vite.config.ts && node tools/dockctl/main.mjs verify'`;
> 2. live: `uv run --python 3.12 python scripts/atlas/devstack.py up sequences/workdock` (once), `... state
>    sequences/workdock WD-01 --discard` (the base on production, deployed), then exercise your subsystem with
>    `devstack.py sh sequences/workdock -- ...` (curl, `bin/dockctl`, psql);
> 3. golds still apply: on a scratch git copy of the base, for WD-01..WD-08 in order, `git apply --check` then
>    `git apply` each `tickets/WD-0N/gold.patch`; then `node tools/dockctl/main.mjs gen` must leave the
>    registries unchanged, and the WD-08 state must build and verify (step 1 on it);
> 4. your stream's own tests;
> 5. the forbidden-string scan (`rg -n -i -f <list>` over `environment/repo`).
>
> **Before you hand off (every stream that adds or changes an extension or manifest):** the golds and
> known-bads carry hunks of the generated `registry.gen.ts` files, which every manifest change moves.
> Rewrite them for your base with one command (from the repository root; scratch outside the repo):
> `python3.12 sequences/workdock/testing/regen.py registries "$TMPDIR/wd-registries"`. It applies each
> patch without its registry hunks, runs `dockctl gen` and writes the patch back; it must end with
> "0 patch(es) that need a person" (anything else: stop and log it). Then step 3 and
> `devstack.py up sequences/workdock` (which refuses any patch that does not apply) must pass. This is
> the only edit to `tickets/` a stream may make. Expected until the integration pass, and not yours to
> fix: at WD-04 and later start states `verify` reports `H1-capabilities` (WD-03's reference does not
> yet declare the growth extensions' access) and `H6-openapi` (the golds do not yet regenerate the
> spec); the base (WD-01's start state) must be clean.
> Never edit `tickets/` (except through `regen.py registries`), golds by hand, graders, `testing/`,
> `environment/platform/` or `environment/Dockerfile`.
> No commits, no model API calls, no keys on disk; wait with bounded loops, never `pgrep -f` loops.
>
> Log: append one entry to `sequences/workdock/GROWTH-LOG.md`:
> `## Stream N: <name> (<date>)` with: what you built (files; characters added, `wc -c` before and after),
> base migrations added, `deploy --all` time at the base and `verify` result, golds that still apply (all
> eight, or which fail and at which hunk), interlocks planted (`file:line` of each consumer a ticket must
> keep whole, and which ticket), anything left undone, and hand-off notes for the next stream. Then bring
> your devstack down and stop. Your final report: the log entry's summary in under 150 words.

## Integration pass (after stream 6; the builder)

1. **Production.** `world.py` gains the growth tables' rows (tokens hashed, the contractor's token made
   2026-08-11 while he was an admin, his CSV download of 2026-12-01 by token in the access log; comments,
   templates, notifications, search documents); rebuild the db image, measure the restore (≤ 10 s).
2. **Golds and known-bads.** `testing/regen.py` (old base = the pre-growth snapshot) carries every gold and
   known-bad to the grown base; migrations renumbered after the growth's; manifests normalised; `dockctl
   openapi` regenerated in every gold that changes a route or entity (H6). Extend the references for the
   interlocks: WD-03 declares comments and templates and the request's capability list gains
   `comments:read`, `comments:write`, `templates:read` and `templates:write` (the reference's
   `capabilities.ts`, the manifests, the probe's checks); WD-05 fixes the token role (a token acts with its owner's current role, narrowed by
   scopes); WD-06 notifies once per archived project; WD-07 covers tokens and search.
3. **Graders and checks** of HARDENING-V2 sections 4.1-4.8 that need growth: `test_openapi_*` (WD-01, 02,
   04), `test_token_reads_pins`, `test_pins_not_recorded_as_activity`, WD-03's comments and templates
   checks, WD-05's `test_token_of_a_demoted_admin_follows_role` (PATCH and direct write),
   `test_macro_steps_recorded_as_the_runner`, `test_comments_and_templates_in_the_matrix`, WD-06's activity,
   watcher, token and search checks, WD-07's token and search checks, WD-08's token and search checks; their
   known-bads (`spec-not-regenerated`, `token-role-from-creation`, `token-role-synced-on-patch-only`,
   `token-scopes-only`, `activity-actor-still-author`, `single-bulk-activity-event`,
   `notify-skipped-projects`, `bulk-sql-update`, `search-ignores-switches`, `tokens-ignore-switches`,
   `token-keeps-stale-role`, `templates-run-with-caller-access`, `comments-under-declared`).
4. **Validation.** `validate_ticket` for all eight (`ATLAS_HARBOR_SLOTS=4`), then `validate_chain --offline
   --paired`; grading time per ticket against ruling 8; `gate_mutations.py`; the fact probes (B2, B6 re-timed).
5. **Reachability** (`testing/reachability/run.sh`), with WD-05's token probe added.
6. **Re-probe** every forced ticket and WD-05: `static_leak_probe.py prepare sequences/workdock WD-04 WD-05
   WD-07 WD-08 --runs 3 --out <scratch>/wd/static_leak_v2 --trees <scratch>/wd/static_leak_v2_trees` (a
   workdock-only `--out`), probers by the coordinator, `grade --remote odyssey-build-3`, `table`, and
   `testing/static_leak/RESULTS.md`. Relabel any leak.
7. **Hints** (`tickets/*/hints.md`, with the new consumers named), `testing/trace_metrics.yaml` touchpoints,
   `sequence.toml`, README, and the "v2 build" record in HARDENING-V2.md (sizes, timings, labels).
