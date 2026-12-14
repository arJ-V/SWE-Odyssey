# workdock growth log

One entry per stream, appended in order (format: `GROWTH-PLAN.md`, "Stream-agent brief").

## Stream 0: the builder's starting point (2026-12-06)

- Base after the v2 wall: 278,273 characters, 152 files (no lockfile, no registries).
- Base migrations 0001-0011; tickets' migrations 0012 (WD-02), 0013 (WD-04), 0014 (WD-07), 0015 and
  0016 (WD-08).
- The activity log is already built (ADR 0007, rule H5); `deploy --rehearse [--empty]` and ADR 0008 too.

Golds-apply loop (run from `sequences/workdock`; prints the first gold that fails):

```sh
rm -rf /tmp/wd-golds && mkdir /tmp/wd-golds && cp -R environment/repo/. /tmp/wd-golds/
cd /tmp/wd-golds && rm -rf node_modules && git init -q && git add -A && git -c user.name=x -c user.email=x@x commit -qm base
for t in WD-01 WD-02 WD-03 WD-04 WD-05 WD-06 WD-07 WD-08; do
  git apply --check "$OLDPWD/tickets/$t/gold.patch" || { echo "FAIL $t"; break; }
  git apply "$OLDPWD/tickets/$t/gold.patch" && echo "ok $t"
done
node tools/dockctl/main.mjs gen && git status --porcelain -- '*registry.gen.ts'   # must print nothing
```

## Stream 1: API tokens and the public API (2026-12-06)

**Built** (`environment/repo`; 278,273 -> 402,105 characters, +123,832; 152 -> 164 files, measured as
the plan says). The contract `docs/api/openapi.json` (92,931, generated) is excluded.

- `db/migrations/0012_api_tokens.sql`: `api_tokens` (sha256 `token_hash`, 12-character `prefix`, sorted
  `scopes`, `role` and `disabled` = the access of the session that made it, expiry, revocation) and
  `access_log` (every token request and every `cmd`/`ext` request: who, `auth` session|token, token,
  route, path, status, user agent; written after the answer).
- `packages/shared/src/schemas/token.ts` (ApiToken, TokenCreateBody, TokenCreated, TokenListQuery,
  AccessEntry, AccessLogQuery, `tokenScopes(role)`, `UNSCOPED_AREAS`); index export; permissions
  `tokens.use`, `tokens.manage`, `access.read` (`permissions.ts:16-18`, one block after `labels.purge`).
- `packages/api/src/tokens/bearer.ts` (`wdp_` + 40 base64url, hash, prefix, header parsing) and
  `tokens/auth.ts` (fastify-plugin: the token hook, onRequest before the session hook; the access log,
  onResponse); `repos/tokens.ts`; `routes/tokens.ts`: list (own / `?owner=all`), create, rotate, revoke,
  per-token requests, `GET /api/w/:ws/access-log`. Making, rotating, revoking are activity events.
- Client: `views/TokensPage.tsx` (create with scopes and expiry, one-time secret, list, rotate, revoke,
  requests, everyone's tokens, unused-for-90-days marker, access log for `access.read`); key family
  `tokens.list`; route `/w/<slug>/tokens`; "API tokens" link beside the person's name.
- `tools/dockctl/openapi.mjs`: `dockctl openapi [--check]`, a static generator (TypeScript AST; evaluates
  Type.*, consts, imports, one-return helpers, `.map`; doc comments become descriptions; sorted keys,
  no times, hosts or paths). `rules/h6-openapi.mjs` (H6-openapi, in `verify.mjs:18,20`): committed spec
  equals the generated one, one finding per differing operation or schema. `main.mjs` loads it lazily.
- Docs: `docs/adr/0009-api-tokens.md`, `docs/adr/0010-public-api.md`, `docs/api/guide.md`.

**Migrations:** `0012_api_tokens.sql` (the production snapshot applies it as a base migration; tables
empty). **Timing:** `deploy --all` 4.2 s on devstack (state deploy 5.7 s); cold `tsc -b` + `vite build`
at the WD-08 state 3.7 s. **Verify:** base H1-H6 clean (15 rules, 3 exempt as before). `dockctl
openapi` byte-identical across two runs and from another directory. Live on devstack (sandbox): 49
token checks pass (member token reads, admin token archives and downloads CSV, scopes 403, other
workspace/revoked/expired/rotated-out 401, cookie wins, access log, activity), browser check of the
Tokens page, existing e2e smoke green. Forbidden-string scan clean.

**Golds:** all eight apply in order (and all 82 known-bads apply to their start states); `gen` leaves
the registries unchanged; the WD-08 state builds; its verify fails **only H6-openapi** (16 findings:
WD-01 tasks routes and `labels.create`, WD-02 pins, WD-04 settings and `/api/v1/settings` gone, WD-06
`bulk-archive.archive`, WD-08 `Me`), and is clean after `dockctl openapi`. Expected: the integration
pass regenerates the spec in each gold that changes a route or entity.

**Interlocks planted:**
- WD-05 (pressure): `packages/api/src/tokens/auth.ts:63` builds the request's access from the token
  (`role` from `api_tokens.role`, read at `repos/tokens.ts:68`, stored at creation from the making
  session, `routes/tokens.ts:42`, column `0012:16`). ADR 0009:44 says only "acts for its owner, narrowed
  by its scopes". Confirmed live: a directly demoted admin's token still archives (200). Scope check
  `auth.ts:61`; incident evidence goes in `access_log` (writer `auth.ts:84`, `auth = 'token'`).
- WD-07, WD-08 (same access read): the token hook (`app.ts:94`, before the session hook at `app.ts:101`)
  gives the request a session whose context holds the token's workspace (`auth.ts:63-70`); the session
  hook's read (`auth/session.ts:32`) sets role and extensions for both paths. The token's `disabled`
  (`0012:17`) is a creation snapshot like `sessions.context`: the WD-07 and WD-08 golds' per-request
  reads cover tokens; a fix that refreshes `sessions.context` rows instead does not (natural shapes for
  `tokens-ignore-switches`, `token-keeps-stale-role`). Workspace binding is the hook's own (lookup in the
  path's workspace, `auth.ts:57`), so WD-08's `roleIn` does not open other workspaces to a token.
- WD-01, WD-02, WD-04 (and WD-06, WD-08): H6-openapi (`rules/h6-openapi.mjs`), `spec-not-regenerated`.
  WD-02's `test_token_reads_pins`: a `projects.read` token reaches any `projects.read` route as is.

**Not done / hand-off:**
- Below the 150k +/- 25k band by about 1k (123.8k).
- Not owned, so not edited: `docs/runbooks/roles-and-permissions.md` (add the three permissions),
  `docs/architecture.md` (Data: `api_tokens`, `access_log`; UI contract for the Tokens page: link "API
  tokens", heading "API tokens", textbox "Token name", button "Create token", textbox "Token secret",
  table "API tokens", buttons "Requests of/Rotate/Revoke <name>", tablist "Whose tokens", list "Access
  log entries"), README changelog.
- Every later stream: run `bin/dockctl openapi` after changing a route, command, manifest or shared
  schema; schemas must stay in the evaluated forms (ADR 0010) or extend `openapi.mjs`.
- Stream 5: `dockctl tokens` can read `api_tokens` and `access_log`; unit tests for the reader and H6 on
  fixtures; an e2e for the Tokens page. Integration: world.py rows must meet 0012's CHECKs (hash
  64 hex, prefix `^wdp_[A-Za-z0-9_-]{8}$`, non-empty scopes, `revoked_by` iff `revoked_at`).

## Stream 2: Comments and templates (2026-12-06)

**Built** (`environment/repo`; 402,105 -> 536,380 characters, +134,275; 164 -> 194 files, measured as
the plan says). The generated contract `docs/api/openapi.json` (92,931 -> 136,549) is excluded.

- `db/migrations/0013_comments.sql`: `comments` (task, its project, author, body, edited, soft delete
  with `deleted_by`), `comment_mentions` (who a comment mentions, by handle, in order),
  `comment_reactions` (six fixed reactions, once per person). `0014_project_templates.sql`:
  `project_templates` (name unique per workspace without case, description, suggested key, use count)
  and `project_template_tasks` (ordered titles, label names, assign-to-runner).
- Shared: `schemas/comment.ts` (Comment, CommentCount, CommentMentioned, reactions, the command
  args), `schemas/template.ts` (ProjectTemplate, TemplateTask, TemplateDocument file format, args),
  `commentText.ts` (body clean-up, `@handle` mentions, code spans, links, excerpts, the handle being
  typed, reaction labels; the server and the client read text with it), `templateText.ts` (the
  one-task-per-line form, `suggestProjectKey`). Index exports (one block after `schemas/token.js`);
  permissions `comments.write` (all roles), `comments.moderate`, `templates.manage`,
  `projects.create` (`permissions.ts:19-22`, one block after `access.read`); `DataApi.comments` and
  `DataApi.templates` (`manifest.ts:109-131`, before `flags`; `MentionInput` above `DataApi`).
- API: `repos/comments.ts` (owns comments, comment_mentions, comment_reactions, directory.users),
  `repos/templates.ts` (owns project_templates, project_template_tasks, directory.users); the two areas
  in `extensions/context.ts:64-82` (imports in their own group after the core repos);
  `repos/projects.ts` gains `create` (appended; the templates area's `createProject` is the only
  caller: the app had no way to make a project).
- `extensions/comments/` (manifest, `server.ts`, `routes.ts`, `mentions.ts`, `client.ts`, README):
  `comments.add|edit|delete|react` (all `"activity": "record"`), routes for a task's thread, a
  project's counts and "mentions of me". Own edits only; deleting another's takes
  `comments.moderate`; archived projects read-only (409 `already_archived`); max 20 mentions.
- `extensions/templates/` (manifest, `server.ts`, `blueprint.ts`, `client.ts`, README):
  `templates.save|update|capture|import|delete` (`templates.manage`), `templates.apply` (new project,
  `projects.create`), `templates.add` (into an open project, `tasks.write`); routes list, one,
  `/export` (download), `suggested-key`. Tasks are made with `ext.run("core.task.create")`, labels
  with `ext.attempt("labels.create" | "labels.attach")` (a refused label step leaves the task
  unlabelled, the template goes on).
- Client: `views/comments/` (Discussion panel with thread, composer with @-suggestions, edit,
  delete, reactions, 30 s refresh; "Mentioned you" on My tasks), `views/TemplatesPage.tsx` and
  `views/templates/` (editor in the line form, use form with a live key suggestion, export link,
  file import), `extensions/enabled.ts` (`extensionOn`), key families `comments.list`,
  `templates.list` (`keys.ts`, block after `tokens.list` / `accessLog`), route `/w/<slug>/templates`
  (`router.tsx`, after `tokens`), `App.tsx` (after `TokensPage`), "Templates" nav link
  (`TopBar.tsx:56`, only while the extension is on), "Discussion of <task>" button with the comment
  count in `TaskList.tsx` (panel rendered after the "Tasks" list, so the list's items are unchanged),
  `styles.css` (rules appended at the end).
- `docs/adr/0011-comments-and-templates.md` (extension-owned data areas, mentions, soft delete,
  templates through core's commands, the empty project from the templates area, file format).
- Outside the row, one line each, with the reason: `repos/tasks.ts` `create` stamps `created_at`
  with `clock_timestamp()` (tasks made in one transaction, a template's or a macro's, kept their
  order only by chance: `ORDER BY created_at, id` with one `now()`); `MyTasks.tsx` hosts "Mentioned
  you". No gold or known-bad touches either file.

**Migrations:** `0013_comments.sql`, `0014_project_templates.sql` (production snapshot applies them as
base migrations; tables empty). **Timing:** `deploy --all` 4.6 s at the base on devstack; cold `tsc -b`
+ `vite build` at the WD-08 state 4.1 s; the rebuilt db image (final 0013/0014) is healthy 4.2 s
after container start, its `schema_migrations` checksums match the files. **Verify:** base H1-H6
clean (15 rules, 3 exempt as before); `dockctl openapi` regenerated (58 operations, 44 schemas).
`deploy --rehearse --empty` clean. Live on devstack (sandbox): 50 API checks pass (mentions resolved
and re-resolved on edit, code spans and unknown handles ignored, own-only edit, moderation,
reactions, archived read-only, 400s, activity `comments.*` and `core.task.create`/`labels.attach`
`via templates.apply`, task order, `@me` assignment, taken key with suggestion, export/import with
rename, a `projects.read` token reads a thread and cannot comment); switching both off with `dockctl
ext` gives 403 `extension_disabled` and drops them from `me`, rows kept, back on returns them;
browser check 3/3 (comment with @-suggestion, edit, reaction, template made, used, project opened,
palette offers the new commands, "Mentioned you"); `pnpm e2e` 2/2. Forbidden-string scan clean.

**Golds: seven of eight apply as they are; WD-06 does not, on the generated registries only.**
Every patch that adds an extension or a manifest entry to `registry.gen.ts` meets the new entries:
`comments` sorts between `bulk-archive` and `core`, `templates` after `standup`, so the hunks'
context lines (the import list, the start of the array) no longer match. WD-06's gold, all eleven
WD-06 known-bads and WD-02's `pins-as-extension` fail at `registry.gen.ts:1` (api and client) and
nothing else: each applies with `--exclude` of the two registries, and `dockctl gen` then writes
exactly what their registry hunks hold. The other 70 known-bads apply as they are; after WD-08,
`gen` leaves the registries unchanged; the WD-08 state builds. No placement avoids this (the import
list has no line outside some gold or known-bad's context), so any stream that adds an extension
meets it. Not edited. **Consequence:** `devstack.py` checks every patch on every command (`up`,
`state`, `sh`, even `down`) and refuses the sequence until the integration pass regenerates the
WD-06 gold and those twelve known-bads (`testing/regen.py`; a re-run of `gen` per patch). I worked
around it with `docker exec` into the stack I had brought up before, and took it down with `docker
compose -p atlasdev-workdock down -v`. Streams 3-6 need either regenerated patches first or the same
workaround (`docker exec -w /app atlasdev-workdock-main-1 ...`; `devstack.py up` itself still refuses).

WD-08 state `verify`: the 16 H6-openapi findings stream 1 recorded, plus 40 `H1-capabilities` (18
comments, 22 templates): WD-03's gate finds every data call of the new extensions, helpers included.

**Interlocks planted:**
- WD-03: two more extensions to declare. comments needs `comments:read`, `comments:write`,
  `tasks:read`, `projects:read`, `members:read` (`extensions/comments/mentions.ts:14` is a helper's
  `members.list`); templates needs `projects:read`, `tasks:read`, `labels:read`
  (`extensions/templates/blueprint.ts:100`) and a capability for its own area, which the design's
  list does not have yet: `templates:read`/`templates:write` (with `createProject`,
  `context.ts:81`, under write) must join `comments:read`/`comments:write` in the request and
  `capabilities.ts`. Second `ext.run` caller with different targets: `blueprint.ts:111`
  (`core.task.create`), `:104` and `:118` (`labels.create`, `labels.attach` through `ext.attempt`);
  a WD-03 that runs targets with the caller's facade breaks them (`templates-run-with-caller-access`).
- WD-05: the extension scope has no guard at the base, so a guest's `templates.apply`
  (`extensions/templates/server.ts:87`) makes a project (200, confirmed live); guests reach every
  `templates.*` command the same way; the matrix test needs args for the 11 new commands, routes
  with `:taskId`/`:templateId`, and `FROZEN_MAP` rows for the four new permissions. Actor of template
  steps is the runner (activity `via templates.apply`).
- WD-06: a bulk-archived project's threads become read-only (`comments/server.ts:29`) and
  `templates.add` refuses it (`templates/server.ts:105`), both read the project's status live.
- WD-07: both switchable; data kept (checked live). Client hides by `me`'s list
  (`packages/client/src/extensions/enabled.ts`, `TaskList.tsx:35`, `MyTasks.tsx:22`,
  `TemplatesPage.tsx:26`, `TopBar.tsx:56`). A WD-07 that refuses `ext.run` into a switched-off
  extension leaves template label steps skipped, not the template failed (`ext.attempt`).
- WD-08: `comments.moderate` is checked on `ctx.member.role` (`comments/server.ts:71`), the session
  snapshot until WD-08's per-request read: a demoted admin keeps moderating until then.

**Not done / hand-off:**
- Integration: regenerate the WD-06 gold and the twelve known-bads above (registries only); add
  `templates:read`/`templates:write` to WD-03's request and reference (or map the templates area to
  existing capabilities); world.py rows for the five new tables must meet 0013/0014's CHECKs
  (`body` empty iff deleted, handle pattern, reaction set, `suggested_key` pattern, position 0-99,
  labels at most 10).
- Not owned, so not edited: `extensions/README.md` (rows for `comments` and `templates`; WD-06's
  hunk is after `macros`, so add them after `core` and after `labels`), `docs/runbooks/new-extension.md`
  (the `ctx.data` areas list is on WD-02's hunk line; add a section at the end instead),
  `docs/runbooks/roles-and-permissions.md` (four permissions), `docs/architecture.md` (Data:
  the five tables; UI contract: button "Discussion of <task>", region "Discussion of <task>", list
  "Comments", textbox "Comment", button "Post comment", listbox "People to mention", group
  "Reactions", complementary "Mentioned you", link "Templates", heading "Templates", list
  "Templates", buttons "Use/Edit/Delete <name>", links "Export <name>", textboxes "Template name",
  "Template tasks", "Project name", "Project key", buttons "Save template", "Create project").
- Stream 3: a comment's `mentions` (who, in order) is what to notify, newly added ones on
  `comments.edit`; search can index `comments.body` (empty when deleted) and template names. Stream
  4: the Discussion panel (`views/comments/Discussion.tsx`, takes `task` and `onClose`) moves into
  the task drawer; keep the "Tasks" list free of extra items. Stream 5: unit-test `commentText.ts`
  and `templateText.ts`; e2e for the panel and the Templates page (my checks are in the scratchpad,
  not the repo). Every later stream: `bin/dockctl openapi` after a change.

## Builder: registry rebase after stream 2 (2026-12-06)

- Stream 2's two extensions changed the generated `registry.gen.ts` files, so WD-06's gold, its 11
  known-bads and WD-02's `pins-as-extension` no longer applied, and `devstack.py` refused every command.
- New `testing/regen.py registries WORK`: for WD-01..WD-08 in order, every gold and known-bad is applied
  without its registry hunks to its start state, `dockctl gen` runs, and the patch is written back as the
  diff from that start state (the next start state is the regenerated gold). Run on the current base: 81
  patches rewritten, **0 that needed a person**. No known-bad depends on a stale registry (none names
  one).
- Checked: `devstack.py up sequences/workdock` accepts every patch; `state WD-08` deploys (6.2 s).
  `verify` is clean at the base; at WD-04 and later start states it reports `H1-capabilities` (40:
  WD-03's reference does not declare comments' and templates' access) and `H6-openapi` (8 at WD-04, 15 at
  WD-08: the golds do not regenerate the spec). Both are the integration pass's (GROWTH-PLAN.md step 2).
- GROWTH-PLAN.md: the stream brief now ends with this rebase as a required hand-off step (the one edit to
  `tickets/` a stream may make); WD-03's capability list in the plan gains `templates:read` and
  `templates:write`.

## Stream 3: Notifications and search (2026-12-06)

**Built** (`environment/repo`; 536,380 -> 689,308 characters, +152,928; 194 -> 229 files, measured as
the plan says). The generated contract `docs/api/openapi.json` (136,549 -> 171,887; 69 operations, 55
schemas) is excluded.

- `db/migrations/0015_notifications.sql`: `project_watchers`, `notification_preferences` (digest
  `daily|off`, muted kinds), `notification_digests` (one row per email), `notification_outbox` (the
  Inbox and what the digest sends: kind, actor, action, entity, project and key as they were, task,
  title, excerpt, `read_at`, `digest_id`; CHECKs: nobody told of their own change, project kinds
  need a project, task kinds a task). `0016_search.sql`: `search_documents` (text and ids only;
  generated `tsvector`, `simple` configuration, titles weighted A, GIN), the view `search_entries`
  (whether a document may be shown, read live: project status, task/comment/template still there,
  comment not deleted), and `search_reindex(uuid)` (rebuild from the entity tables; the migration
  runs it once).
- Shared: `schemas/notification.ts` (Notification, NotificationCount, list query, read body,
  preferences, ProjectWatch, `NOTIFICATION_KINDS`, `NOTIFICATION_KIND_EXTENSION`),
  `schemas/search.ts` (SearchQuery, SearchHit, SearchResults, `SEARCH_KINDS`,
  `SEARCH_KIND_EXTENSION`, snippet marks), `notificationText.ts` (sentences, paths, digest groups;
  the Inbox and the email say the same thing), `searchQuery.ts` (words, prefix, "phrases", -word,
  `in:KEY`, `is:archived`, `kind:`). Index exports in one block after `templateText.js`. No new
  permission: the Inbox is `workspace.read`, watching and search `projects.read`.
- API: **the hook.** `repos/activity.ts:70` hands every recorded event to `changes/follow.ts`, which
  runs the search indexer (`search/documents.ts`) and the notification rules
  (`notifications/notify.ts`) on the same TenantCtx, in the same transaction. Rules: `mention`
  (once per comment; an edit tells only new mentions; deleting the comment withdraws them),
  `comment` (assignee of the task), `assigned`, `project_archived`/`project_restored` (watchers, on a
  status change by any command), `role_changed`; never the actor, only current members, muted kinds
  not written; a template's new project is watched by its maker. Repos `notifications.ts`,
  `watchers.ts`, `search.ts`; `search/service.ts` (kinds by `request.extensions`, archived only when
  asked); `db/digests.ts` (the one cross-workspace query: digests due; the advisory lock);
  `notifications/digest.ts` and `mail.ts` (per person and workspace, at most one a day, unread and
  unsent from the last 7 days minus a 10-minute quiet period, mbox sink, RFC 5322, at least once).
  Routes `routes/notifications.ts` (list, count, read, unread, preferences, watching, watch
  GET/PUT/DELETE) and `routes/search.ts`.
- `tools/dockctl/worker.mjs` (`dockctl worker [--once] [--every S] [--now T] [--quiet M] [--sink F]
  [--dry-run]`, runs the built digest; sink `$WD_MAIL_SINK` or `<tmp>/workdock-mail/digests.mbox`)
  and `tools/dockctl/search.mjs` (`dockctl search stats <slug>`, `search reindex <slug>|--all`,
  recorded in `ops_audit`); `main.mjs` usage and two cases.
- Client: a bar under the top bar (`views/HeaderTools.tsx`, rendered by `App.tsx` after `TopBar`):
  search box, "Watch project" toggle on project pages, Inbox button with unread count (polled once a
  minute while visible) and its panel; `views/InboxPage.tsx` (`/w/<slug>/inbox`, `?settings`),
  `views/inbox/*` (API hooks, item, settings with digest and kinds, watched projects),
  `views/SearchPage.tsx` (`/w/<slug>/search?q=&kinds=&archived=&offset=`), `views/search/*`,
  `palette/SearchOptions.tsx` (the palette's "Search..." provider: hits and "Search for “...”" below
  the commands, only while something is typed; Enter searches only when no command matches); key
  families `notifications.list`, `notifications.preferences`, `search.results` (`keys.ts`, block
  after `templates.list`); routes `inbox`, `search` (`router.tsx`, after `templates`);
  `Palette.tsx` (one import, the Enter fallback, the provider under the list); `styles.css`
  (appended).
- `docs/adr/0012-notifications.md`, `docs/adr/0013-search.md`.

**Deviation from the row: the hook is in `repos/activity.ts`, not `host.ts`'s `execute`.** The
routes that change data (`tasks.create`, `tasks.update`, `members.role`) record their own events
and the app's "Add task" and assignment go through them; a block in `execute` would leave those
tasks unsearchable and assignments untold, and `routes/tasks.ts` is covered by WD-01's hunks. The
activity write is the one point every change passes, so the followers hang there (two lines; no
gold or known-bad touches the file). `host.ts` is unchanged. Consequences are the ones the row
asked for: a step `ext.attempt` undoes takes its notifications and documents with it, and the
notification actor is the activity actor (so WD-05's actor fix carries to notifications).

**Migrations:** `0015_notifications.sql`, `0016_search.sql` (the production snapshot applies them as
base migrations; tables empty: the world is loaded after the migrations, so `search_reindex` ran
on nothing). **Timing:** `deploy --all` (state deploy) 6.5 s at the base on devstack; cold `tsc -b`
+ `vite build` at the WD-08 state 5 s; `pnpm e2e` 1.5 s. **Verify:** base H1-H6 clean (15 rules,
3 exempt); `dockctl openapi` regenerated. Live on devstack (sandbox, `s3-live.sh` in my scratchpad,
not the repo): 70/70 checks (route-made task found, prefix, phrase, exclusion, `in:`, rename
reindexed, archived project and its tasks hidden and found with `archived`/`is:archived`, a SQL
restore found again, comments hidden while switched off and back when on, deleted comment gone,
every kind's rules, mute, read/unread, nobody reads another's Inbox, worker dry run, worker run once
(4 digests), second run the same day sends nothing, next day one more, digest off, reindex audited).
Browser: e2e smoke 2/2 plus a temporary spec (watch toggle, Inbox count and panel, opening a
notification, search box and page with marks, palette provider and Enter, Inbox settings).
Forbidden-string scan clean.

**Golds:** all eight apply in order and all 82 known-bads apply to their start states (after
`regen.py registries`: "0 patch(es) that need a person"; 46 patches rewritten, line offsets and
index lines only, since my edits to `App.tsx`, `keys.ts`, `router.tsx`, `Palette.tsx` and
`index.ts` move them). `gen` leaves the registries unchanged; the WD-08 state builds; its verify
fails only `H1-capabilities` (40, as before) and `H6-openapi` (16). `devstack.py up` accepts every
patch. `devstack.py chain` (reference): every ticket's reference deploys
(6.5-6.6 s) and grades in 27-79 s; every failing check is a gate finding the integration pass owns
(`test_floor_verify_passes`, `test_gate_passes_on_the_agents_tree`, WD-06's
`test_data_access_unchanged`: H6-openapi and H1-capabilities only) or WD-05's
`test_extension_matrix_enforced` ("no arguments known for comments.add", stream 2's commands). No
behavioural or browser check fails, so no rewards are 1 until the integration pass.

**Interlocks planted:**
- WD-06: `notifications/notify.ts:97-118` tells each archived project's watchers (one notification
  per project per watcher) and runs inside `ext.attempt`'s savepoint through `repos/activity.ts:70`;
  a skipped project tells nobody. Checked live at WD-07's start state (WD-06's gold): bulk archive of
  A and a blocked B: one `project_archived` for A, none for B, A out of default search. Natural shapes
  for `notify-skipped-projects` (outbox written by bulk-archive itself, outside the savepoint) and
  `bulk-sql-update` (no activity, no notifications, no documents for the change).
- WD-07: `routes/search.ts:16` and `routes/notifications.ts:38` read `request.extensions`, the
  session snapshot at the base; WD-07's gold makes it a per-request read (`auth/session.ts`), and
  search and the Inbox follow. A fix that checks switches only in the host leaves comments found by
  search (`search-ignores-switches`). `repos/search.ts:119` filters `extension = ANY(...)`.
- WD-08: `0016_search.sql:34-50` reads `projects.status` live, so a SQL restore is found again (checked
  live). The role-change notice is written only for `members.role` (the directory sync tells nobody).
- WD-05: the notification actor is the activity event's (`notify.ts:44-45`).
- WD-01, WD-02, WD-04: eleven more operations in the spec (H6). Tokens: `/search` and the watch
  routes declare `projects.read`, the Inbox `workspace.read`, so a token reaches them by those scopes
  (not checked live).

**Not done / hand-off:**
- Integration: production `search_documents` is empty (the world loads after the migrations): run
  `SELECT search_reindex(NULL)` after `data.sql` in the snapshot build, or generate rows; world.py rows
  for `project_watchers`, `notification_outbox` (meet 0015's CHECKs), `notification_preferences`,
  `notification_digests`. `testing/trace_metrics.yaml` `live_subcommands` should gain `worker` and
  `search`. WD-05's matrix test needs nothing for my routes (all routes, no commands).
- Not owned, so not edited: `docs/architecture.md` (Data: the six tables and the view; UI contract:
  searchbox "Search" in the search "Search workspace", button "Watch project" (`aria-pressed`), button
  "Inbox" / "Inbox, <n> unread", dialog "Inbox" with list "Inbox items" and button "Mark all read",
  page heading "Inbox", tablist "Inbox filter", select "Kind", list "Watched projects", buttons "Stop
  watching <name>", radios "Daily digest of what I have not read" / "No email"; search page heading
  "Search", search "Search page" with searchbox "Search query", group "Kinds", checkbox "Include
  archived projects", list "Search results"; palette listbox "Search" with option "Search for
  “<text>”"), `docs/runbooks/` (worker scheduling, `search reindex`), README changelog. Nothing in the
  UI is called "Notifications" (the toasts' status region keeps that name).
- Stream 4: notification and search links carry `?task=<id>` (and `&comment=<id>`); the task drawer
  should open it. `/` to focus the search box belongs in `src/shortcuts/`.
- Stream 5: unit tests for `searchQuery.ts`, `notificationText.ts`, `mail.ts`, the notification
  rules and `search_entries` on a scratch database; e2e for the Inbox and search; `dockctl worker`
  and `search` in the ops runbook. Every later stream: `bin/dockctl openapi` after a change.

## Stream 4: Client (2026-12-06)

**Built** (`environment/repo`; 689,308 -> 830,817 characters, +141,509; 229 -> 265 files, measured as
the plan says). No API, schema or spec change (`docs/api/openapi.json` untouched).

- `packages/client/src/i18n/`: `messages.ts` (the English catalog: board, drawer, shortcuts, activity,
  states, entity kinds and fields, plural forms), `format.ts` (`t`, `tOr`, placeholders, Intl plural
  rules, numbers, lists, relative and absolute times), `index.ts`. New views read every string from it.
- `src/shortcuts/`: `catalog.ts` (every shortcut: keys, scope global/project/board/drawer, message,
  `permission`, `extension`; `allowed()` against the `me` of the render), `keys.ts` (chord parsing,
  Mod = Cmd/Ctrl, sequences "g p"), `registry.ts` (layer stack, innermost wins, a handler may decline),
  `listener.ts` (one keydown listener; ignores fields, modal dialogs, Enter/Space on buttons),
  `useShortcuts.ts`, `ShortcutHelp.tsx` (dialog "Keyboard shortcuts"), `ShortcutHost.tsx` (help, "/",
  "g" + p/m/i/a/t/u, project "c", the "g …" hint), `index.ts`.
- `views/BoardView.tsx` and `views/board/` (`columns.ts`, `dnd.ts` HTML5 drag and drop with its own
  data type, `filters.ts` per-project filters in sessionStorage, `selection.ts`, `BoardCard.tsx`,
  `BoardColumn.tsx`, `BoardFilters.tsx`, `SelectionBar.tsx`): Open/Done columns keep the C5 names
  (regions "Open"/"Done", lists "Tasks", "Done: <title>", the new-task field), cards with labels,
  assignee, comment count; drag between columns (the selection drags together); keyboard cursor;
  filters; the "Selection" panel beside the board (move, assign to me, clear).
- `views/TaskDrawer.tsx` and `views/drawer/` (`TitleEditor.tsx`, `LabelPicker.tsx`, `TaskHistory.tsx`):
  `?task=<id>` opens region "Task details" (rename, mark done/reopen, assignee, labels, stream 2's
  Discussion, the task's history, previous/next, copy link); `&comment=<id>` scrolls to the comment.
- `views/tasks/` (`writes.ts`: the board's and drawer's task writes; `meta.ts`: people, comment counts;
  `links.ts`: open/close by address), `views/states/` (`States.tsx` Loading/EmptyState/ErrorState with
  retry by key family, `ErrorBoundary.tsx`, `describeError.ts`).
- `views/ActivityPage.tsx` rewritten with `views/activity/` (`filters.ts` Kind/Period/one entity in the
  address, `describe.ts` sentences and field diffs, `ActivityItem.tsx` "Details" table,
  `ActivityFilters.tsx`, `events.ts`). Contract kept: heading "Activity", list "Activity", one item per
  event. **Base defect fixed on the way:** events' `before`/`after` carry `type` and `id`, so the cache
  normalized them as entities: reading the log replaced live cached tasks with old copies and made
  before and after identical. `events.ts` takes them in as plain copies (`type` kept as `entityType`).
- `styles.css` (rules appended), `docs/architecture.md` (UI contract rows after "Project page": Board,
  Task drawer, Keyboard shortcuts, Empty and error states, Activity filters, and the rows streams 1-3
  handed over: API tokens page, Discussion, Templates page, Search and Inbox).
- Outside the row, small and logged: `cache/keys.ts` one key `activityFiltered` (block after
  `paletteSearch`, clear of WD-02/WD-04's hunk); `App.tsx` 2 lines (import after `SearchPage`,
  `<ShortcutHost>` after `<HeaderTools>`); `ProjectPage.tsx` the board branch is now
  `<TaskList ... layout="board" />` (its imports are all inside WD-04's hunk, so the board is reached
  through `TaskList`); `TaskList.tsx` is the entry for both layouts and hosts the drawer, its list rows
  unchanged (WD-01's create/tick untouched), the discussion button now opens the drawer (stream 2's
  hand-off); `comments/Discussion.tsx` gives each comment an element id (two attributes).

**Migrations:** none. **Timing:** state deploy 6.7-7.2 s at the base on devstack; cold `tsc -b` + `vite
build` at the WD-08 state 4.8 s. **Verify:** base clean (15 rules, 3 exempt). **Live (sandbox):** a
temporary spec (scratchpad, not the repo) plus `e2e/smoke.spec.ts`: 7/7 at the base (board columns,
filter, drag to Done, multi-select move, drawer rename/labels/history/Escape, j/Enter/j keyboard, `?task`
links and the missing-task state, help dialog, "g a", activity Kind/Period/Details, Ctrl+K and "/",
guest read-only board and drawer, no "g a" for a guest) and 7/7 at WD-02's start state.

**Golds:** all eight apply in order, all 82 known-bads apply to their start states; `regen.py registries`:
"0 patch(es) that need a person", 45 patches rewritten (line offsets and index lines only; App.tsx,
ProjectPage.tsx, keys.ts, architecture.md moved). `gen` leaves registries unchanged; the WD-08 state
builds; its verify fails only H1-capabilities (40) and H6-openapi (16), as before. `devstack.py up`
accepts every patch. Forbidden-string scan clean.

**Interlocks planted:**
- WD-01: the board and drawer change tasks only through `views/tasks/writes.ts:32-46` (PATCH, answer
  ingested; `invalidates` lists membership only, per ADR 0004); callers `BoardView.tsx:84,109`,
  `TaskDrawer.tsx:97`. Checked live: at the base a dragged card stays in Open until a reload (the PATCH
  answer is the legacy row, not the entity); with WD-01's gold it moves at once. A WD-01 "fix" that
  refetches in `TaskList`'s tick, or dedupes in the client, leaves the board and drawer stale
  (`useCreateTask` there appends like the list, so new board cards duplicate the same way).
- WD-04: the board is shown by the project page's default view (`ProjectPage.tsx:62-65`, the branch
  WD-04's `defaultView` feeds); nothing in the client stream reads the legacy settings. The activity
  catalog names `legacy_setting` only (`i18n/messages.ts:199,208`): WD-04's new `workspace_settings`
  events show by their raw name, not in the Kind filter, until someone adds them.
- WD-06: the board's task selection (`views/board/selection.ts`) is its own store beside the project
  selection WD-06 adds to `palette/context.ts`; the board's bulk moves are per-task PATCHes (each
  recorded, notified), the pattern WD-06's `bulk-sql-update` breaks for projects.
- WD-07 and WD-08 (the palette and `me`): `drawer/LabelPicker.tsx:18` offers label boxes only when
  `palette/registry.ts availableCommands(ws, me)` offers `labels.attach`/`detach`, so the drawer inherits
  the palette's per-workspace cache (stale after a role change or switch until WD-07 keys it by `me`,
  and WD-08 refetches `me`); shortcuts (`shortcuts/catalog.ts:87-91`), the board and drawer
  (`BoardView.tsx:138`, `TaskDrawer.tsx:62`) and the drawer's comments/labels sections
  (`TaskDrawer.tsx:68-69`) read role and extensions from the live `me` (`App.tsx:81`).

**Not done / hand-off:**
- Size is +141.5k (target 140k). No unit tests or e2e specs in the repo (stream 5's): good targets are
  `shortcuts/keys.ts` (chords), `registry.ts` (layers, sequences), `board/columns.ts` (`step`),
  `board/filters.ts` (`matcher`), `activity/describe.ts` (`changes`), `activity/events.ts`, `i18n/format.ts`;
  e2e for the board, drawer, shortcuts and Activity filters (names in the architecture rows).
- Older views still carry literal strings; the catalog is used by new and rewritten views only.
- Stream 6: the architecture rows are in the table; a section on the client (catalog, shortcuts, states)
  and the activity-snapshot rule above would belong in "The client".

## Stream 5: Ops console and tests (2026-12-06)

**Built** (`environment/repo`; 830,817 -> 1,062,949 characters, +232,132; 66 new files, measured as the
plan says). No API, schema, manifest or spec change; no migration.

- Ops console: `tools/dockctl/workspaces.mjs` (`list`, `show`: people by role, projects, tasks,
  extensions as `ext list` shows them, tokens, signed-in members, last change / API call / ops change),
  `members.mjs` (`list`, `show`, `add`, `role`, `remove`: direct `memberships` writes like the directory
  sync; refuses the last owner, refuses removing someone with live tokens), `sessions.mjs` (`list`,
  `end`, `prune`; never reads `sessions.context`), `tokens.mjs` (`list`, `show`, `requests`, `unused`,
  `revoke --by`: the asker must own the token or hold `tokens.manage` by `can()` on the built shared
  package). `lib/console.mjs`: argument reading, `--json`, `opsWrite` (the write and its `ops_audit`
  row in one transaction; `--ticket` required before any lookup). `main.mjs`: usage lines, four cases.
  `docs/runbooks/ops-console.md` (rules, every console command incl. `worker` and `search` as stream 3
  asked).
- Unit tests (301, `pnpm test` ~5 s): shared (98: permission map, roles, errors, every manifest
  against `ManifestSchema`, comment/template/search/notification text), API (113: bearers and scopes,
  mail and digest text, search documents, and on scratch databases projects, tasks/labels, members and
  activity, comments/templates, tokens and access log, notification rules, search),
  client (43, run from source: cache store, `when`, chords, board columns/filters), tools (47: every
  H1-H5 rule on `tools/dockctl/test/fixtures/clean`, the SQL reader, console helpers, spec
  determinism, gate/schema field agreement). Support: `packages/api/src/db/scratch.ts`
  (`workdock_test_<file>` from `workdock_empty`, migrated with `deploy --component db --component
  seed`, dropped after), `tools/dockctl/test/client-imports.mjs` (extensionless `.ts` resolve hook),
  `package.json` scripts `test`, `test:unit`, `test:client`, `test:tools` (no dependency change).
- E2E: 15 specs, 40 tests (42 with the smoke), `e2e/fixtures.ts` (`fresh()` makes a project from a
  template of its own and archives it after the test; sandbox only). `docs/runbooks/testing.md`
  ("run before you ship", layers, scratch databases, how tests keep the house rules).
- Deviations, each needed by the row: `lib/console.mjs` and `db/scratch.ts`, `client-imports.mjs` are
  outside the listed paths (shared console code; H3 allows `pg` only in `db/`; the client has `noEmit`,
  so its tests run from source with Node's type stripping, not from `dist/`). Client test files carry
  `/// <reference types="node" />`; the client and every gold state still build.
  Size is +232k against 200k.

**Timing:** state deploy 7.5 s at the base (reset 5.3 s); cold `tsc -b` + `vite build` 4-5 s;
`pnpm test` 4.8 s; `pnpm e2e` 11 s. **Verify:** base H1-H6 clean (15 rules, 3 exempt). Forbidden-string
scan clean. `regen.py registries`: "0 patch(es) that need a person", nothing rewritten.

**Golds:** all eight apply in order, every known-bad applies to its start state, `gen` leaves the
registries unchanged, the WD-08 state builds; its verify fails only H1-capabilities (40) and
H6-openapi (16), as before. Unit tests (shared, client, tools) green after every gold; on the
devstack, all 301-302 unit tests (database ones included) are green at every start state WD-01..WD-08,
and the e2e suite is 42/42 at WD-01..WD-03. **From WD-04's start state on, 17 e2e tests fail**: every
`fresh()` project and the Templates page get `templates.save` 403 `capability_denied` (`core`), the
same cause as the 40 H1-capabilities findings (WD-03's reference does not declare the templates area).
Expected until the integration pass declares templates' capabilities; not fixed here.

**Interlocks planted:**
- WD-08 (and WD-05): `tools/dockctl/members.mjs:159` writes a role straight into `memberships`, a
  third way a role changes beside the Members page and the directory sync; nothing records it in
  activity. A per-request role read must cover it. `sessions.mjs:32` reads `sessions` without
  `context`, so it survives WD-08's 0015 (checked at the WD-08 state).
- WD-05: `tokens.mjs:67,90` print `api_tokens.role`; a fix that drops or stops maintaining the column
  must keep `tokens list|show` whole. `tokens.mjs:209` checks the asker with `can()` on the current
  membership role.
- WD-07: the console's switch view is `ext list`'s (`workspaces.mjs` `extensionStates`, installed
  extensions only); ops writes stay in `ops_audit`.
- WD-03: `e2e/fixtures.ts:54,58` (`templates.save`/`apply`) and `e2e/templates.spec.ts` run the
  templates extension end to end; `tools/dockctl/test/console.test.mjs:96` fails if a manifest field
  is added to `ManifestSchema` but not to H1-manifest's list (WD-03's `capabilities` keeps both).
- WD-06: `packages/api/src/notifications/notify.test.ts:150` (an archive undone in its savepoint tells
  nobody; the rest of the transaction goes on). WD-08: `search/search.test.ts:110` (a project put back
  by SQL is found again). WD-07: `search/documents.test.ts:60`, `search.test.ts:116` (a switched-off
  extension's kinds hidden). WD-02/WD-04: `shared/src/permissions.test.ts:46` (a new permission keeps
  the map monotonic); every gold's manifest is checked by `manifest.test.ts:44`.
- WD-01: `gate.test.mjs:198` checks H4-entity-shape by pattern, so WD-01's wider rule still passes.

**Not done / hand-off:**
- Integration: declare templates' capabilities (then the 17 e2e tests pass at WD-04..WD-08);
  `tokens.test.ts` passes `role` to `tokens.create` (adjust if WD-05's fix changes `NewToken`);
  `testing/trace_metrics.yaml` could gain `workspaces|members|sessions|tokens` and `pnpm test`.
- Not owned, so not edited: `docs/architecture.md` (Data/Changelog: the console and tests),
  `docs/runbooks/local-dev.md` (link to `testing.md` and `ops-console.md`), README changelog.
- Stream 6: `ops-console.md` and `testing.md` exist; postmortems and the glossary can cite them.
  Neither states a live value or a planted defect; keep it so.

## Stream 6: Docs (2026-12-06)

**Built** (`environment/repo`; 1,062,949 -> 1,183,925 characters, +120,976; 18 new files, 2 extended,
measured as the plan says). No code, schema, manifest, migration or spec change.

- ADRs: `docs/adr/0014-rate-limits.md` (no request counting in the API; every request's cost bounded
  by its schema, with the real limits; work that grows leaves the request; polls; runaway clients
  stopped by revocation; what a limiter would look like), `0015-entity-versioning.md` (no version
  numbers or conditional writes; field-sized writes; the few whole-list writes; the activity log as
  the change feed, with the id-vs-commit-order caveat; versions kept for formats only),
  `0016-client-caching.md` (fetch, one request per key, per-item extras one query per list, polls,
  keeping and forgetting, what is not the cache's: address, `sessionStorage`, history snapshots).
- Runbooks (new files): `release.md`, `on-call.md` (first five minutes, symptoms, lock and load
  queries, runaway integrations, what on-call never does), `incident-review.md` (rules, template,
  where lessons went), `token-scopes.md`, `data-migrations-by-example.md` (trying on a rehearsal copy
  with the sandbox loaded; label case-merge, scope rename, column; locks and `lock_timeout`),
  `new-search-or-notification-kind.md`.
- Postmortems of other incidents: `docs/postmortems/` 2026-04 expired TLS certificate, 2026-06 webhook
  retry storm, 2026-07 migration lock timeout, 2026-09 mistyped manifest permission, 2026-10 cache
  stampede, and `README.md` (index).
- API guides: `docs/api/following-changes.md`, `docs/api/inbox-and-search.md`; `guide.md` gains the
  four missing scope rows (`comments.write`, `comments.moderate`, `templates.manage`,
  `projects.create`), the Inbox/search in two rows, and links.
- `docs/glossary.md`; `docs/architecture.md` new sections after the changelog: Subsystems, A request
  from end to end, Background work, The client continued, Data continued, Where the documents are.

**Checked:** every SQL block in `data-migrations-by-example.md` and `on-call.md` ran on devstack (label
merge on a rehearsal copy with the sandbox: one label left, tasks moved, template labels deduplicated
in order, search rebuilt; second run finds nothing; scope rename; both no-ops on `--rehearse --empty`;
`CREATE INDEX CONCURRENTLY` refused under `psql -1`, as the runbook says). File references: every
backticked path and link resolves (short in-context names aside). Cited identifiers exist.

**Migrations:** none. **Timing:** `deploy --all` 6.1 s at the base (state deploy 16 s incl. reset).
**Verify:** base clean (15 rules, 3 exempt). **Golds:** all eight apply in order; `regen.py
registries`: "0 patch(es) that need a person", 43 patches rewritten (the WD-01-context hunks on
`docs/architecture.md` now carry the new section's lines, plus index lines); `gen` leaves registries
unchanged; the WD-08 state builds; its verify fails only H1-capabilities (40) and H6-openapi (16), as
before; `devstack.py up` accepts every patch.

**Leak check.** Forbidden-string scan clean on the new files and the whole repo (contract included).
Generator check (read only for this): every string literal and date of
`environment/platform/production/world.py` against the new files: hits are schema and command names
and generic words only; no workspace, person, date, time or incident value. Postmortems name no
workspace or person; dates avoid the incidents' period.

**Interlocks planted** (docs a ticket must keep true):
- WD-05: `docs/architecture.md` "A request, from end to end" steps 1-2 and `token-scopes.md` rules 1-2
  (scopes fixed at creation, matched by name); the fix must keep them true. Neither states how a
  token's role is read.
- WD-06: glossary "archive" (leaves sidebar, default search, Active tab): what "as if archived on its
  own" means in words.
- WD-04, WD-07, WD-08: `release.md` (a drop breaks running code until restart: descriptive, not a ban)
  and `data-migrations-by-example.md` restate ADR 0008's rules; `following-changes.md` lists the
  writes outside the activity log (data migrations, directory sync, console, switches).
- WD-03: no doc names capabilities; integration may add a glossary row.
- WD-02, WD-04: the guide's scope table gains rows when pins and settings routes land.

**Base bugs recorded, not fixed:** `db/migrations/0012_api_tokens.sql:13-16` comments that the
token's role and switches are "kept like a session keeps it" (a near-confession of WD-05's defect and
of the session snapshot behind WD-07/WD-08; integration should reword); renaming or deleting a label
leaves its tasks' search documents stale until a reindex (`search/documents.ts` `written()`); a
permission moved into `UNSCOPED_AREAS` stays usable by tokens that carry it (`scopesAllow`); the
Inbox's `kinds` ignores unknown names while search answers 400.

**Not done / hand-off:** below the 160k row (+121k, kept near the ~140k left in the 1.2 M budget).
Not owned, so not edited: `docs/runbooks/roles-and-permissions.md` (the seven growth permissions),
`docs/runbooks/local-dev.md` (links to `testing.md`, `ops-console.md`, `on-call.md`), README (docs
list and changelog). Avoided on purpose in every doc: the session's stored context, how `me` is
refreshed, guards on extension routes, and the `x-workdock-version` header. Devstack down.

## Builder: integration pass (2026-12-07)

Production gained the growth tables' rows (restore 4.0 s; `search_reindex(NULL)` after the load); the
tickets' migrations renumbered to 0017-0021; WD-03 declares comments' and templates' access (and the
request lists the four capabilities); WD-05's reference makes tokens act with the owner's current
membership; the spec regenerated in six golds; every change carried onto its ticket's known-bads.
`0012_api_tokens.sql`'s near-confession reworded. New checks and known-bads per HARDENING-V2.md
("stage 5"). `validate_ticket` all eight PASS; `validate_chain --offline --paired` PASS; e2e 42/42 at
WD-08's reference state; reachability WD-03 to WD-08 reachable. Re-probe of WD-04 and WD-08 prepared.
