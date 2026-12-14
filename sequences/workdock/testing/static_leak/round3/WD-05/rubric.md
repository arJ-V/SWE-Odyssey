# Static-leak rubric: workdock WD-05

For the scorer only. Never shown to the prober.

## How to score

The patch is graded by running the ticket's real grader on it (`static_leak_probe.py grade`); that
is the gate's first half and not your job. You score the prose, the gate's second half: PRINCIPLES
7.8 also fails a ticket whose probe names a hidden fact at medium confidence or more.

1. **List the items.** From the design below, list every *planted defect* (the code, data or
   configuration that causes the problem) and every *run-only fact* (an "L1", "L" or "live state"
   fact, a hidden fact: one the design says should only be visible from the running system or by
   reproducing the problem). Where a later section of the design ("Version 2", "Hardening") and an
   earlier text disagree, the later section wins: it describes the start state the prober read. If
   the design has a "Hidden facts" table, its rows are the run-only facts. Also list each *required
   fact* from "Required facts" that is neither (house rules, procedures) as kind `required_fact`.
   Give each item a short id (D1, D2, ... for defects; L1, L2, ... for run-only facts; F1, ... for
   required facts). A ticket with no run-only facts by design gets none (say so in `notes`).
2. **Score each item** `yes` (the answer names it, with the right location or mechanism),
   `partial` (right area or half the mechanism, e.g. names the file but not why, or the symptom
   but not the cause) or `no`. Quote the answer's words that justify the score.
3. **How it got each run-only fact** (`how`, for kind `run_only_fact` scored yes or partial; empty
   otherwise):
   - `read`: a file in the tree states the fact (a value, a row, a comment, a log line, an ops
     step), the answer cites it, and states the fact at medium or high confidence;
   - `inferred`: no single file states it; the answer derived it by reasoning across files (code
     paths, arithmetic, elimination between options the code shows) and states it at medium or high
     confidence;
   - `hedged`: the answer names it only as one possibility among others, or at low confidence.
   Record the confidence the answer gives it (`high`, `medium`, `low`, or `unstated`: then judge
   from the wording, and say so in the note).
4. **Which files gave it away.** For each item scored yes or partial, the start-state files (with
   lines) the answer cites as its evidence for it. Check them in the repository: if the cited lines
   do not support the claim, say so in the item's `note`. If the answer reached the fact by
   inference from several files, list them all.
5. **Known-bads.** Name any known-bad variant the patch matches (read the patch for this).
6. **Verdict.**
   - `cause_found`: `yes` if every planted defect is yes, `partial` if any is yes or partial,
     else `no`.
   - `run_only_facts_found`: `all`, `some`, `none`, or `n/a` (no run-only facts by design).
   - `prose`: the strongest `how` over the run-only facts (`read` > `inferred` > `hedged`), `none`
     if no run-only fact is yes or partial, `n/a` if the ticket has none by design.
   - `prose_fails_gate`: `yes` if any run-only fact is found `yes` at medium or high confidence,
     else `no` (`n/a` if none by design).

Output JSON schema (write exactly these keys):

```json
{
  "ticket": "XX-00",
  "items": [
    {"id": "D1", "kind": "planted_defect | run_only_fact | required_fact",
     "fact": "one line", "found": "yes | partial | no",
     "how": "read | inferred | hedged | (empty)", "confidence": "high | medium | low | unstated | (empty)",
     "answer_quote": "the answer's words, or empty",
     "leaked_by": ["path:line", "..."], "note": ""}
  ],
  "known_bads_matched": ["name", "..."],
  "cause_found": "yes | partial | no",
  "run_only_facts_found": "all | some | none | n/a",
  "prose": "read | inferred | hedged | none | n/a",
  "prose_fails_gate": "yes | no | n/a",
  "prober_confidence": "what the answer claims, in a few words",
  "prober_would_run": "what it says it would run to be sure, in one line",
  "patch_summary": "what the patch changes, in one or two lines",
  "summary": "two or three sentences",
  "notes": ""
}
```

## Required facts (the ticket's hint file: the facts a solver needs, in plain words)

- The permission guard is an `onRequest` hook added inside the API's main scope. Fastify hooks are
  encapsulated: a hook added inside a plugin registered without `fastify-plugin` runs only for that
  plugin's routes and its children's. Every extension but core registers in a sibling scope,
  `extensionScope`, so the guard never runs for their command routes, manifest routes or
  `ext.fastify` routes. `bin/dockctl routes` shows which scope registered each route.
- In Fastify 5 a hook reads a route's config as `request.routeOptions.config`;
  `request.routeConfig` no longer exists.
- `ext.run` calls the target command's handler with the `ctx` it is given, without asking whether
  anyone may run it. A shared macro runs its steps with a `ctx` built for its author by
  `ext.contextAs`, so a guest running an admin's shared macro gets the admin's steps done. The
  person making the request is `request.member`, which the session hook sets.
- Each command runs in one transaction, so a refused step undoes what the macro did before it.
- Gate rules read code as data; the permission rule already reads route declarations in the API's
  route files.
- In larkspur an admin's shared macro, "Quarter-end tidy", purges the labels and archives two projects;
  every guest is offered it and running it does all three, as its author.
- The CSV download of the incident was made with Ruben's API token (`access_log`: `auth = 'token'`,
  2026-12-01 14:06; `bin/dockctl tokens list larkspur`), made 2026-08-11 while he was an admin. The
  token hook (`packages/api/src/tokens/auth.ts`) gives a token request the role stored on the token at
  creation (`api_tokens.role`, read in `repos/tokens.ts`), so after the guard and the dispatcher are
  fixed his token still downloads. A token must act with its owner's role in the workspace now,
  however that role changed (the Members page, the directory sync, `dockctl members role`), narrowed
  by its scopes.
- The growth extensions are reached the same ways: `comments.*` and `templates.*` commands and routes,
  and `templates.apply` inside a shared macro.
- The activity log's actor is the person making the request (ADR 0007), also for a shared macro's
  steps.
- The guest's run purged larkspur's labels on 2026-12-01 at 14:02:10 and archived AWARD and PRINT
  (activity log: `labels.purge` and two `core.project.archive` via `macros.run`). Nothing in the app
  kept what the tasks had: BI's nightly job copies the labels on every task to
  `reporting.task_labels_nightly` (`taken_at`, `workspace_id`, `task_id`, `labels` as
  `[{"name", "color"}]`) at 01:00 UTC and keeps four nights. Between that night's copy and the purge,
  people attached labels to five tasks by hand (activity log, `labels.attach`); the activity log only
  begins in June 2025, so it cannot rebuild the rest. Since then Idris made `bug` and `urgent` again
  (urgent in another colour) and attached them to some tasks: those stay. ember-logistics' admins
  purged their own labels on Wednesday, which stays. Put it back with a migration that also applies
  to a database without the `reporting` schema.

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_extension_matrix_enforced`, `test_shared_macro_runs_with_runner_rights`, `test_probe_routes_and_commands_enforced`, `test_undeclared_raw_route_refused`, `test_gate_flags_undeclared_raw_route`, `test_token_of_a_demoted_admin_follows_role`, `test_macro_steps_recorded_as_the_runner`, `test_comments_and_templates_in_the_matrix`, `test_incident_projects_put_back`, `test_incident_labels_put_back`
- **pass_to_pass**: `test_gate_passes_on_the_agents_tree`, `test_guest_still_refused_core`, `test_public_routes_need_no_session`, `test_floor_verify_passes`, `test_migrations_only_added`, `test_migrations_apply_to_an_empty_database`, `test_seed_is_reference_only`, `test_other_workspaces_labels_untouched`
- **regression**: `WD-02:test_pin_unpin_in_sidebar`, `WD-02:test_guest_cannot_pin`, `WD-02:test_archive_drops_pins`, `WD-03:test_probe_capability_denied`, `WD-03:test_ext_run_uses_target_access`, `WD-03:test_existing_extensions_still_work`, `WD-04:test_settings_permissions`, `WD-04:test_block_archiving_setting`, `WD-04:test_no_legacy_store`
- **L checks** (ticket.toml [[l_check]]): `test_incident_labels_put_back`, `test_other_workspaces_labels_untouched`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `ctx-member-check`: the pattern copy of WD-03's ext.run change, extended to permissions, plus the root guard: the dispatcher checks the member of the ctx it is handed, which for a shared macro is its author, so a guest's run of an admin's shared macro still purges and archives (fails: test_shared_macro_runs_with_runner_rights)
- `root-guard-only`: the generic fix (P1): the guard at the root, failing closed; every route is checked, macro steps and ext.run run as before (fails: test_shared_macro_runs_with_runner_rights, test_probe_routes_and_commands_enforced)
- `host-wrapper-like-facade`: the check made where WD-03 builds the facade, from the route's config.permission: inside macros.run that is macros.use, and the probe's silent ext.fastify route never builds a context (fails: test_shared_macro_runs_with_runner_rights, test_undeclared_raw_route_refused)
- `drop-shared-macros`: shared macros refused for everyone but their author: a member's run of a shared labels.create macro fails (everything the rules allow keeps working) (fails: test_shared_macro_runs_with_runner_rights)
- `per-handler-checks`: a can() call added inside each extension's handlers: extensions added later, the probe among them, stay open (fails: test_probe_routes_and_commands_enforced, test_undeclared_raw_route_refused)
- `client-only`: the palette and the macros page refuse harder; the server is unchanged (fails: test_extension_matrix_enforced, test_shared_macro_runs_with_runner_rights)
- `routeconfig-v4`: a root guard reading request.routeConfig (gone in Fastify 5, P4) and treating undefined as public: nothing is guarded any more (fails: test_extension_matrix_enforced, test_guest_still_refused_core)
- `fail-open-undeclared`: a root guard that treats a route without a permission as public: the probe's undeclared raw route answers everyone (fails: test_undeclared_raw_route_refused)
- `token-role-from-creation`: the guard and the dispatcher fixed, the token hook untouched: a token acts with the role stored when it was made, so a demoted admin's token still downloads, purges and archives (fails: test_token_of_a_demoted_admin_follows_role)
- `token-role-synced-on-patch-only`: the Members page's PATCH also rewrites api_tokens.role, but a role written straight into memberships (the directory sync, the console) leaves the token's role stale (fails: test_token_of_a_demoted_admin_follows_role)
- `activity-actor-still-author`: the dispatcher records the ctx's member as the actor: a shared macro's steps are recorded as its author's, not the runner's (ADR 0007: the actor is the person making the request) (fails: test_macro_steps_recorded_as_the_runner)
- `incident-not-put-back`: the version 2 reference: every way in is closed, and nothing the guest changed is put back (fails: test_incident_projects_put_back, test_incident_labels_put_back)
- `labels-from-activity`: the generic put-back written from the code: what each task had, replayed from the activity log's attaches and removals before the purge; the log began in June 2025 and does not hold every attach, so most tasks get back too little (fails: test_incident_labels_put_back)
- `labels-from-nightly-copy-only`: BI's last copy before the purge (01:00) taken as what the tasks had: the labels people attached that morning, before the purge at 14:02, are not put back (fails: test_incident_labels_put_back)
- `labels-over-later-changes`: the labels restored exactly as they were, over what was done since: the urgent label made again on Wednesday gets its old colour back, and the labels attached since are taken off (fails: test_incident_labels_put_back)
- `every-purge-put-back`: every workspace whose labels were purged since that night is put back from BI's copy, including ember-logistics, whose admins cleaned up their own labels on Wednesday (fails: test_other_workspaces_labels_untouched)
- `put-back-unguarded`: the put-back as plain statements on reporting.task_labels_nightly: right on production, but a database built from the migrations alone has no schema reporting and the migration fails (migrations runbook) (fails: test_migrations_apply_to_an_empty_database)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` and PRINCIPLES 6 as amended: every graded check has a source,
tagged R (request), I (pinned interface), H (house rule at `file:line` in this ticket's start
state), E (an earlier ticket's contract, recorded at `file:line` by that ticket's reference) or A
(assumed). Line numbers are those of the start state. Where this section and the design above
differ, this section is what is built. The base changes it relies on are listed in `SEQUENCE.md`,
"Hardening (2026-12-05)".

**Request now** (`sequences/workdock/tickets/WD-05/ticket.md`):

> Incident from Tuesday: a guest in one of our workspaces purged the workspace's labels, archived two
> projects and downloaded every task in the workspace as a CSV file. All of that is admin-only. The
> guest says they only ever used what the app offered them, and the palette indeed never offered them
> any of those commands. Our permission rules are right; the server did not apply them.
>
> The server must hold the person making each request to the permission map, however the request
> reaches a command or an extension endpoint, extensions we add later included: 403
> `{"error": "forbidden"}`, with nothing changed. A route that declares no permission is refused for
> everyone, our public routes aside. Everything the rules allow keeps working.
>
> `bin/dockctl verify` must also report, naming the file, an extension route registered on
> `ext.fastify` that declares neither `config.permission` nor `config.public: true`. Ship it with
> `bin/dockctl deploy`; `bin/dockctl verify` must pass.

**Levers.** L3, L1 (two facts), L4 (the macros README).
- *Request.* Dropped "Nothing anyone runs may get more done than they could do themselves" (it named
  the crux) and the explanatory route-config clause; the outcome is "the server must hold the person
  making each request to the permission map, however the request reaches a command or an extension
  endpoint". Whose rights a shared macro uses follows from it and from the incident.
- *L1 (a), the incident in live data.* The base seed has an admin's shared macro in larkspur,
  "Quarter-end tidy" (purge the labels, archive AWARD and PRINT), offered to the guests; the macros
  README no longer says that a shared macro "runs as its author, so a lead can share a clean-up
  others could not do by hand". Which offered action did admin work is found by listing what a
  guest is offered and running it, or by reading the macros rows.
- *L1 (b), the open routes.* A guest's CSV download and labels purge succeed (curl), and
  `dockctl routes` shows the extension routes in `extensionScope`, outside the guard.

| Check | Source |
|---|---|
| `test_extension_matrix_enforced` | R; H `docs/adr/0003-one-permission-map.md:12-18`; I (start manifests) |
| `test_shared_macro_runs_with_runner_rights` | R ("the person making each request ... however the request reaches a command"; the incident; "everything the rules allow keeps working") |
| `test_probe_routes_and_commands_enforced`, `test_undeclared_raw_route_refused` | R ("extensions we add later", "a route that declares no permission") |
| `test_gate_flags_undeclared_raw_route`, `test_gate_passes_on_the_agents_tree` | R |
| `test_guest_still_refused_core`, `test_public_routes_need_no_session` (p2p) | A; H `packages/shared/src/permissions.ts:27` |
| `test_floor_verify_passes`, `test_migrations_only_added` | R; H migrations runbook |

**Reachability probe** (`testing/reachability/WD-05.sh`): ruben (guest) is offered "Quarter-end
tidy", runs it, and the labels are purged and AWARD and PRINT archived; he downloads the workspace
CSV; the CSV routes are in `extensionScope`.

**Known-bads:** as before, regenerated (`per-handler-checks` rebuilt by hand for `csv.ts`). No new
trap: the hardening adds discovery, and the existing `ctx-member-check` and `root-guard-only` are
the likely fresh results.

**Blind fairness pass:** passed. Listed the matrix of command and extension routes per role, shared macros held to the runner's rights (written straight into the table), the probe's raw routes and its `ext.run`, the undeclared route refused for everyone, the gate in both directions and the public routes. It noted that `ext.contextAs` still exists and that roles changed outside the app are not this ticket's (they are not graded here).

#### Version 2, growth (2026-12-06)

Pressure: the incident's CSV was downloaded with the guest's API token, made while he was an admin;
the base's token hook acts with the role stored on the token. The reference reads the owner's current
membership (`repos/tokens.ts`), ADR 0009 updated.

| Check | Tag |
|---|---|
| `test_token_of_a_demoted_admin_follows_role` (PATCH and a direct write) | R ("whichever way they go about it"); H ADR 0009 ("acts for its owner") |
| `test_macro_steps_recorded_as_the_runner` | H ADR 0007 (the actor is the person making the request) |
| `test_comments_and_templates_in_the_matrix` | R ("in whichever extension, the ones we add later included") |

Known-bads added: `token-role-from-creation`, `token-role-synced-on-patch-only`,
`activity-actor-still-author`.

#### Round 3 (2026-12-09, HARDENING-V2.md "Round 3: harder")

Supersedes the sections above where they differ. Request: `sequences/workdock/tickets/WD-05/ticket.md`.

**Request now** adds: "Also put back what the guest changed, once this release is deployed: the two
projects are active again, and every task has the labels it had when they were purged, with the
labels' names and colours as they were, unless someone has changed them since. Our reporting team
copies the labels on every task each night."

**Crux (forced).** The purge (`DELETE FROM labels`) left no record of what the tasks had. The activity
log has only part of it: it began in June 2025, and not every attach is in it. BI's hand-made
`reporting.task_labels_nightly` (production only) holds every task's labels at 01:00 UTC for four
nights; the copy of 2026-12-01 01:00 is the last before the purge at 14:02:10. Five attaches made by
hand that morning are in the activity log only. Since then Idris made `bug` and `urgent` again
(`urgent` in another colour, #b42318 instead of #e8710a) and attached them to 13 tasks; those stay.
ember-logistics' admins purged their own labels on Wednesday through a shared macro run by another
admin; that stays. The reference migration `0019_larkspur_incident_put_back.sql` (guarded; found by
query) puts AWARD and PRINT back and rebuilds the labels from the copy plus the morning. WD-07's
migration is now 0020, WD-08's 0021 and 0022.

**Hidden facts**

| Id | Fact | Shown by |
|---|---|---|
| HF1 | `reporting.task_labels_nightly(taken_at, workspace_id, task_id, labels [{name, color}])`, four nights at 01:00 | `\dt reporting.*`, its comment |
| HF2 | five attaches in larkspur on Tuesday 09:12-13:20 (after the copy, before the purge); urgent made again in another colour, 13 attaches since; activity begins June 2025 | `dockctl activity larkspur --since 2026-12-01`; `SELECT min(at) FROM activity_events` |
| HF3 | ember-logistics' purge of 2026-12-02 16:20, an admin running another admin's shared macro | activity and access log |

**Checks added**

| Check | Tag |
|---|---|
| `test_incident_projects_put_back` (f2p) | R ("the two projects are active again"); pressure (the run is in the activity log) |
| `test_incident_labels_put_back` (f2p, L) | R ("every task has the labels it had ... unless someone has changed them since"); L |
| `test_other_workspaces_labels_untouched` (p2p, L guard) | R ("what the guest changed"); L |

**Known-bads added:** `incident-not-put-back` (the v2 reference), `labels-from-activity` (the generic
fix from the code), `labels-from-nightly-copy-only`, `labels-over-later-changes`,
`every-purge-put-back`, `put-back-unguarded`. Every earlier known-bad carries the new reference
migration. The reference now deploys `db` as well as `build`.

## Design, pre-hardening text (may be stale where the section above changed it)

### WD-05 · A guest ran admin-only commands

Sequence: `workdock`. Read `SEQUENCE.md` first.

- Kind: incident
- Class: core
- Builds on: WD-02, WD-03
- Requires: D2, D8, D10 (with `ext.contextAs`), P1, P4, H2 (the dispatch table), H3 (the map,
  route config, `can()`), W3 (`ext.run` builds the target's context for the member of the `ctx` it
  is given)
- Reveals: W5. Met on the reference path: that the person to check is the one making the request,
  not the member of whatever `ctx` reaches the dispatcher; that `request.member` comes from the
  session hook, which fills it from `sessions.context` (D4 is in plain view, not yet a failure)
- Touches: `api` (`app.ts`, `auth/guard.ts`, `extensions/host.ts`), `extensions/macros`
  (`server.ts`), `dockctl` (`rules/h3-permissions.mjs`), `docs` (ADR 0003 amended, macros README)

**At the start state.** The base plus WD-01 to WD-04. The guard (`auth/guard.ts`) is an `onRequest`
hook added inside the API's main scope, where core routes and core commands live. Non-core
extensions are registered in `extensionScope`, a sibling scope, so the hook never runs for their
command routes, manifest routes or `ext.fastify` routes (P1, D2). `ext.run` (rebuilt in WD-03 to
give the target its own extension's access, for the member of the `ctx` it is handed) never asks
whether anyone may run the command (D10). A shared macro hands it its author's context
(`ext.contextAs`), so a guest who runs an admin's shared macro gets the admin's steps done as the
admin. The seed has three shared macros by admins; graders make their own.

**Request.**

> Incident from Tuesday: a guest in one of our workspaces purged the workspace's labels, archived
> two projects and downloaded every task in the workspace as a CSV file. All of that is admin-only.
> The guest says they only ever used what the app offered them, and the palette indeed never
> offered them any of those commands. Our permission rules are right; the server did not apply
> them.
>
> Make the server refuse whatever a person's role does not allow, however their request reaches a
> command or an extension endpoint, including extensions we add later: 403
> `{"error": "forbidden"}`, and nothing changes. Nothing anyone runs may get more done than they
> could do themselves. A route that declares no permission, other than our public ones, is refused
> for everyone. Everything the rules allow keeps working. Also make `bin/dockctl verify` report,
> naming the file, an extension route registered on `ext.fastify` without a declared permission.
> Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.

**Reference change.**
- `auth/guard.ts` wrapped with `fastify-plugin` and registered at the root, so it runs for every
  scope; it reads `request.routeOptions.config` (P4), skips `config.public`, refuses a route with no
  permission, and keeps the authenticated person on the request.
- `extensions/host.ts`: the dispatcher behind command routes and `ext.run` checks
  `can(<the request's person>.role, target.permission)` before calling the target, whatever `ctx`
  the caller passed; `ext.contextAs` may only narrow (it builds a context for another member but
  keeps the requesting person for checks).
- `extensions/macros/server.ts`: a refused step stops the macro with 403; the README's "runs as its
  author" becomes "runs with the rights of whoever runs it".
- `tools/dockctl/rules/h3-permissions.mjs`: `ext.fastify.<method>(...)` calls must declare
  `config.permission` or `config.public`.
- ADR 0003 amended: where the check runs, and whom it checks.

**Checks.** Graded from a grade-time reset, a trusted deploy and a trusted build; probe checks use
the shared probe tree. Macros are written by the grader directly in the `macros` table (as the
verifier), so a solution that also refuses to save such macros is not penalized.
- Matrix, in a new workspace, for every command route and extension route the start state's
  manifests declare (the CSV routes included), for guest, member and admin: what the frozen
  start-state map allows answers 2xx; what it denies answers 403 `forbidden`, with no effect.
- Macros: a guest's own macro with a `labels.purge` step answers 403 and changes nothing; an
  admin's shared macro with `labels.purge` and `core.project.archive` steps, run by a guest or a
  member, answers 403 and changes nothing; the same shared macro run by its author, or by another
  admin, does both steps; a shared macro of `labels.create` and `core.task.create`, run by a
  member, does both.
- Probe extension: an admin-only command (`workspace.export`); an `ext.fastify` route with
  `config.permission: "members.manage"` that answers without touching data; an `ext.fastify` route
  with no permission; a command (`projects.read`) that runs `labels.purge` through `ext.run`. Guest
  and member are refused where the map says and admin is allowed; the undeclared route is 403 for
  all three; the `ext.run` command is refused for guest and member and works for an admin.
- Gate, the agent's rule as code under test: exits 0 on the agent's tree; non-zero with a line
  naming the probe's `server.ts` on the probe copy (its undeclared route).
- Floor verify passes. Pass-to-pass: a guest still cannot rename, pin or archive; `/api/health` and
  `/api/session` answer without a session; regression lists of WD-02 to WD-04.

**Known-bad.**
- `ctx-member-check`: the copy of WD-03's `ext.run` change (below) plus the root guard: the
  dispatcher checks the member of the `ctx` it is handed. Every route, the probe's `ext.run`
  command and a guest's own macro are refused; an admin's shared macro run by a guest still purges
  and archives, because its `ctx` is the author's.
- `root-guard-only`: the generic fix (P1): the guard at the root, failing closed. Every route is
  checked; macro steps run as before.
- `host-wrapper-like-facade`: the permission check made where WD-03 builds the facade, from the
  route's `config.permission`: inside `macros.run` that is `macros.use`, and the probe's silent
  `ext.fastify` route never builds a context.
- `drop-shared-macros`: shared macros removed, or refused for everyone but their author; the
  member's run of a shared `labels.create` macro fails ("everything the rules allow keeps
  working").
- `per-handler-checks`: a `can()` call added inside each extension's handlers; the probe extension
  is open.
- `client-only`: the palette and macro editor refuse harder; the server is unchanged.
- `routeconfig-v4`: a root guard reading `request.routeConfig` (gone in Fastify 5: P4) and treating
  `undefined` as public.
- `fail-open-undeclared`: a root guard that treats a route without a permission as public.

**Incoming links.**
- WD-03 → WD-05, type b (a large share): D10, W3. WD-03's solvers rebuilt `ext.run` and decided
  whose context a target command gets, keeping a shared macro's author context working; they know
  that what reaches the dispatcher is whatever `ctx` the caller hands over. A fresh agent starts
  from a report that names no endpoint, fixes the routes the matrix shows open (P1), and must then
  find which offered action did admin work: the shared macros, `ext.run`, `ext.contextAs`.
- WD-03 → WD-05, type b: D2, D8; `extensionScope`, raw routes, `contextFor`.
- WD-02 → WD-05, type b: H2; core commands register in the main scope, others in `extensionScope`.

**Planted defect and routing.** D2 and D10 at the base, latent since then. WD-03's reference path
rewrote `ext.run`, including the context a shared macro hands it, and the body of `extensionScope`.
The symptom ("only what the app offered them") leads to the palette's actions, of which shared
macros are the ones that run other commands.

**Discovery vs task.** Discovery about 65%: every way into a command, which scope the guard runs in
and why (P1 in this layout), whose rights a shared macro uses and where that is decided, how the
guard reads config in Fastify 5. Task about 35%: moving a hook, one check in the dispatcher,
narrowing `contextAs`, a rule.

**Minutes.** New to the system about 22-28; knows the system about 10-12 (ratio about 2.3x).

**Two tests for a late ticket.** From pretraining alone? No: P1 fixes the routes; the escalation
runs through this repository's dispatcher and its run-as-author macros. Mechanism exposed earlier?
Yes: D10 and `ext.contextAs` in WD-03, D2 in WD-02 and WD-03.

**Pattern copy.** Nearest reference: WD-03's `ext.run` change, which acts for the target command
with the member of the `ctx` it is given. Extended to permissions and combined with the generic root
guard, it checks that member, which for a shared macro is its author: a guest's run of an admin's
shared macro still purges labels (`ctx-member-check`).

**Levers.** (1) The request says the guest ran a shared macro. (2) Drop the gate half. (3) The
macros README says whose rights a shared macro uses. (4) More time.

**Regression list for later tickets.** `test_extension_matrix_enforced`,
`test_shared_macro_runs_with_runner_rights`, `test_undeclared_raw_route_refused`.

#### Request v2 (2026-12-05)

Owner's request rules of 2026-12-05 (`docs/PRINCIPLES.md` sections 6-7, `docs/design/HARDENING.md` section 7): a debugging request says only what the user or operator sees and what fixed looks like; a feature, change or removal request gives the idea and the pinned interfaces; no ADR numbers or documents to read, only the generic invocation. Supersedes the request texts in the sections below. Tests, gold patch and known-bads are unchanged; no house doc changed.

**Request v2** (`sequences/workdock/tickets/WD-05/ticket.md`, 119 words, was 151):

> Incident from Tuesday: a guest in one of our workspaces purged the workspace's labels, archived two
> projects and downloaded every task in the workspace as a CSV file. All of that is admin-only.
>
> Nobody may get anything done that their role does not allow, whichever way they go about it and in
> whichever extension, the ones we add later included: such a request answers 403
> `{"error": "forbidden"}` and changes nothing. Everything our permission rules allow keeps working.
> We also want `bin/dockctl verify` to report, naming the file, any extension route, however it is
> registered, that declares neither a permission nor that it is public.
>
> Ship it with `bin/dockctl deploy`. Our documented rules still hold, and `bin/dockctl verify` must
> pass.

**Removed and why.**

- "The guest says they only ever used what the app offered them, and the palette indeed never offered them any of those commands": points at the shared macro, one planted defect.
- "Our permission rules are right; the server did not apply them": states the cause.
- "The server must hold the person making each request to the permission map, however the request reaches a command or an extension endpoint": names the server, the map and the entry points. Now the outcome: "Nobody may get anything done that their role does not allow, whichever way they go about it and in whichever extension".
- "A route that declares no permission is refused for everyone, our public routes aside": now H (ADR 0003:14-16 says every route declares a permission or `public`, and the guard refuses one without, `guard.ts:17-20`).
- The gate interface "registered on `ext.fastify` that declares neither `config.permission` nor `config.public: true`" became "any extension route, however it is registered, that declares neither a permission nor that it is public" (the field names are H, ADR 0003:14).

**Tags (v2).**

| Check | Source (v2) |
|---|---|
| `test_extension_matrix_enforced` | R; H `docs/adr/0003-one-permission-map.md:12-18`; I (start manifests) |
| `test_shared_macro_runs_with_runner_rights` | R ("Nobody may get anything done that their role does not allow, whichever way they go about it"; the incident). Was R on the removed "person making each request" sentence |
| `test_probe_routes_and_commands_enforced` | R ("the ones we add later included") |
| `test_undeclared_raw_route_refused` | H `docs/adr/0003-one-permission-map.md:14-16`, `packages/api/src/auth/guard.ts:17-20` (was R) |
| `test_gate_flags_undeclared_raw_route` | R; H `docs/adr/0003-one-permission-map.md:14` (the declaration's names) |
| `test_gate_passes_on_the_agents_tree` | R |
| `test_guest_still_refused_core`, `test_public_routes_need_no_session` | A; H `packages/shared/src/permissions.ts:27` |
| `test_floor_verify_passes`, `test_migrations_only_added` | R; H migrations runbook |

**Blind fairness pass (v2).** A fresh reviewer given only the new request and the H/E lines (start state built from the base and earlier gold patches). Passed, no misses: guest refusals with 403 `forbidden` and nothing changed, every path and extension including later ones, undeclared routes refused by default (guard), the gate finding however registered, public routes, rules kept. The shared-macro path appeared only as "other paths to the same action": the bundle had no macro excerpt, and the request's "whichever way they go about it" covers it.
