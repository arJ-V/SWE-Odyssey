# Static-leak rubric: workdock WD-02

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

- Palette commands are declared in their extension's manifest and registered twice: the server
  handler with `ext.command(id, { args, result }, handler)` and the client action with
  `palette.register(id, { run })`. `bin/dockctl gen` regenerates the registries after a manifest
  changes. Pins belong to the built-in core extension, whose commands run in the API's main scope
  under the permission guard.
- Permissions live in one map in the shared package; a new permission goes there, and routes and
  manifests name it. Role names are never compared by hand.
- A repository touches only the tables its `// owns:` header lists. Work that spans owners, such
  as archiving a project and dropping its pins, belongs to the command that orchestrates it: the
  core archive command, which already checks the workspace's archiving rule.
- A new table needs a new migration file; applied migrations are never edited.
- The client cache keeps entities by `type:id`, so an entity nested in an answer replaces the
  cached copy: a nested project must be declared whole in its schema, or Fastify drops the fields
  it does not declare and the smaller copy replaces the full one. List membership changes need the
  writes to invalidate a key family; a new list gets its own family in `cache/keys.ts`.
- React's `useSyncExternalStore` needs a cached snapshot; the house `useQuery` memoizes per query
  version, a hand-written selector over the store must too.
- Pins are the person's own state: the pin commands declare `"activity": "none"` (ADR 0007; rule
  `H5-activity`). `GET /api/w/:ws/pins` needs `projects.read`, which a member's token carries, so the
  mobile app's token reads pins with nothing more. Regenerate the spec (`bin/dockctl openapi`): the
  new route and entity must be in it (`H6-openapi`).
- The mobile app's favourites are in production, in the mobile team's schema `mobile` (owned by
  them; the builder may read it): `mobile.devices` (one row per device, with its `user_id`) and
  `mobile.device_state` (per device and workspace, by `name`). Favourites are the rows named
  `starred`: `[{"project": "<project key>", "at": <epoch ms>}]`, in the order starred. A person may
  have two devices that both starred a project, at different times. Some people starred more than
  ten projects in a workspace, some starred archived projects, guests star too, and some devices
  still hold state for a workspace the person has left. Carry them over in a migration, guarded so
  it also applies to a database without the schema (`bin/dockctl deploy --rehearse --empty`).

## Graded checks (ticket.toml; graded by running the patch, listed for context)

- **fail_to_pass**: `test_pin_unpin_in_sidebar`, `test_guest_cannot_pin`, `test_pin_limit_and_repeats`, `test_pins_listing_shape`, `test_archive_drops_pins`, `test_open_task_count_survives_pins`, `test_token_reads_pins`, `test_pins_not_recorded_as_activity`, `test_mobile_favourites_are_pins`
- **pass_to_pass**: `test_floor_verify_passes`, `test_migrations_only_added`, `test_seed_is_reference_only`, `test_migrations_apply_to_an_empty_database`
- **regression**: `WD-01:test_created_task_listed_once`, `WD-01:test_write_responses_are_entities`, `WD-01:test_gate_flags_non_entity_post`
- **L checks** (ticket.toml [[l_check]]): `test_mobile_favourites_are_pins`

## Known-bad variants (plausible wrong fixes, and why they fail)

- `pins-in-repository`: repos/projects.ts deletes the pins inside archive: everything works, and H3-repositories rejects the statement on sidebar_pins (the natural first attempt) (fails: test_floor_verify_passes)
- `pins-as-extension`: pins built as a new extension: its commands are not core.project.pin and they register in extensionScope, outside the guard, so a guest's pin is accepted (fails: test_guest_cannot_pin, test_pin_limit_and_repeats)
- `filter-archived-on-read`: archived projects filtered out of the pins when read instead of deleting their pins: restoring brings them back (fails: test_archive_drops_pins)
- `archive-not-invalidating`: archive and restore do not invalidate sidebar.pins: the archived project stays in the open sidebar until a reload (fails: test_archive_drops_pins)
- `pin-schema-partial`: the nested project declared with type, id, key, name and status only: Fastify drops the rest (P2), the pin is not the project's answer, and the smaller entity replaces the cached project, so its page loses the open-task count (fails: test_pins_listing_shape, test_open_task_count_survives_pins)
- `pins-recorded-as-activity`: the pin commands declare "activity": "record": every pin and unpin, a person's own state, lands in the workspace's activity log (fails: test_pins_not_recorded_as_activity)
- `spec-not-regenerated`: pins built and registered, docs/api/openapi.json not regenerated: H6-openapi fails floor verify (fails: test_floor_verify_passes)
- `favourites-not-carried`: the version 2 reference, written from the code alone: pins work, and nobody's mobile favourites became pins (they are only in production, in the mobile team's schema) (fails: test_mobile_favourites_are_pins)
- `favourites-copied-whole`: every starred item copied as a pin: guests get pins, archived projects are pinned, people who starred more than ten have more than ten pins, and a project starred on two devices keeps whichever row came first (fails: test_mobile_favourites_are_pins)
- `favourites-pinned-at-release`: the right favourites under the pin rules, but pinned when the migration ran instead of when they were starred: not as if pinned when starred (fails: test_mobile_favourites_are_pins)
- `favourites-unguarded`: the carry-over as a plain statement on mobile.device_state: production passes, a database built from the migrations alone has no schema mobile and the migration fails (migrations runbook) (fails: test_migrations_apply_to_an_empty_database)

## Design, hardened section (and any later version; describes the start state the prober read)

#### Hardening (2026-12-05)

Following `docs/design/HARDENING.md` and PRINCIPLES 6 as amended: every graded check has a source,
tagged R (request), I (pinned interface), H (house rule at `file:line` in this ticket's start
state), E (an earlier ticket's contract, recorded at `file:line` by that ticket's reference) or A
(assumed). Line numbers are those of the start state. Where this section and the design above
differ, this section is what is built. The base changes it relies on are listed in `SEQUENCE.md`,
"Hardening (2026-12-05)".

**Request now** (`sequences/workdock/tickets/WD-02/ticket.md`):

> People want the projects they work in at hand: their pinned projects in the sidebar, under a
> "Pinned" heading (a list named "Pinned projects"), oldest pin first, each person's own pins in each
> workspace. They pin and unpin from the command palette with "Pin to sidebar" and "Unpin from
> sidebar", offered when a project is open: `core.project.pin` and `core.project.unpin`, args
> `{"projectId": "<id>"}`. Owners, admins and members can pin; guests cannot. Ten pins per person per
> workspace at most: the eleventh is refused with 409 `{"error": "pin_limit"}`, while pinning a pinned
> project or unpinning one that is not pinned succeeds and changes nothing. An archived project is
> nobody's pin any more, even after it is restored.
>
> The mobile team reads pins with `GET /api/w/:ws/pins`: the caller's pins, oldest first, as
> `[{"type": "pin", "id", "projectId", "pinnedAt", "project"}]`, where `project` is the project
> entity.
>
> Our house rules hold for all of it (ADRs 0001 to 0006). Ship it with `bin/dockctl deploy`;
> `bin/dockctl verify` must pass.

**Levers.** L3 and L4. Dropped: "The sidebar must follow all of this right away, without a reload"
(H: ADR 0004, every view follows a write) and "where the project is exactly what GET project answers"
(now "the project entity", I, with ADR 0004's one copy per `type:id`). L4: `docs/runbooks/new-command.md`
and `new-extension.md` state rules, not numbered steps. No experiment-only fact was added (position
2); the browser facts it already graded (the nested project replaces the cached one) stay.

| Check | Source |
|---|---|
| `test_pin_unpin_in_sidebar` | R, I; H `docs/adr/0004-normalized-cache.md:9-14` (follows without a reload) |
| `test_guest_cannot_pin` | R; H `docs/adr/0003-one-permission-map.md:12-18` |
| `test_pin_limit_and_repeats` | R, I |
| `test_pins_listing_shape` | I ("`project` is the project entity"); H `docs/adr/0004-normalized-cache.md:7-11` |
| `test_archive_drops_pins` | R ("an archived project is nobody's pin any more, even after it is restored"); H ADR 0004:12-14 |
| `test_open_task_count_survives_pins` | I (the project entity); H ADR 0004:9-11 (a response entity replaces the cached one) |
| `test_floor_verify_passes`, `test_migrations_only_added` (p2p) | R; H `docs/adr/0005-tenancy-and-ownership.md:9-14` |

**Known-bads:** as before, regenerated (archive and restore now also invalidate `tasks.mine` at the
base, so `archive-not-invalidating` removes only `sidebar.pins`).

**Blind fairness pass:** passed. A fresh reviewer given the request and the ADRs, the UI contract, the runbook and `core/server.ts` listed every graded check (pin and unpin through the palette and the API, guests refused and not offered, the limit and repeats, archive drops pins for good, the listing with the whole project entity, the sidebar following without a reload). Open points it raised are not graded (a guest's `GET /pins`, pinning an archived project, ties in `pinnedAt`).

#### Version 2, growth (2026-12-06)

| Check | Tag |
|---|---|
| `test_token_reads_pins` | R ("the mobile team reads pins with GET /api/w/:ws/pins"); H ADR 0009 (a token carries permission names as scopes) |
| `test_pins_not_recorded_as_activity` | H ADR 0007 (personal state is not recorded), rule `H5-activity` |
| `test_floor_verify_passes` (now with `H6-openapi`) | H ADR 0010 |

Known-bads added: `pins-recorded-as-activity`, `spec-not-regenerated`.

#### Round 3 (2026-12-09, HARDENING-V2.md "Round 3: harder")

Supersedes the sections above where they differ. Request: `sequences/workdock/tickets/WD-02/ticket.md`.

**Request now** adds: "Until now the mobile app has kept favourite projects of its own; the mobile
team keeps them in our database. With this release each person's favourites become their pins, as if
they had pinned them when they starred them, and the app reads pins from then on."

**Crux (forced).** The favourites exist only in production, in a schema the mobile team made by hand
(`mobile`, owner role `mobile`; the builder, verifier and reader may read it). The reference's
migration `0017_sidebar_pins.sql` creates the table and then, guarded by `to_regclass`, carries the
favourites over: rows of `mobile.device_state` named `starred`, `[{"project": <key>, "at": <epoch
ms>}]`, per device and workspace; a project once per person and workspace (earliest time across
devices); members and above only; active projects only; the first ten; `pinned_at` the starred time.
The data is generated so that the replay reading ("pinned when starred; the eleventh refused") and the
"ten oldest active" reading agree: nobody with more than ten has an archived favourite, and favourites
are only generated for (person, workspace) pairs whose role never changed.

**Hidden facts** (production only; what the static-leak probe must not name):

| Id | Fact | Shown by |
|---|---|---|
| HF1 | schema `mobile`: `mobile.devices`, `mobile.device_state(device_id, workspace_id, name, value jsonb, updated_at)`; favourites are `name = 'starred'`, project keys with epoch-ms times | `\dn`, `\dt mobile.*`, `SELECT DISTINCT name FROM mobile.device_state` |
| HF2 | 52 guests' lists, 40 lists with an archived project, 8 people with 11-14 favourites, 43 two-device people, 9 states for workspaces the person left | queries on the rows |

**Checks added**

| Check | Tag |
|---|---|
| `test_mobile_favourites_are_pins` (f2p, L) | R (the new sentence, and the pin rules of the same request: guests, archived, ten, oldest first); L |
| `test_migrations_apply_to_an_empty_database` (p2p) | H `docs/runbooks/migrations.md` ("every database we have") |

**Known-bads added:** `favourites-not-carried` (the v2 reference, the generic fix from the code),
`favourites-copied-whole`, `favourites-pinned-at-release`, `favourites-unguarded`. Every earlier
known-bad carries the new reference migration, so it fails for its own reason only.

## Design, pre-hardening text (may be stale where the section above changed it)

### WD-02 · Pin projects to the sidebar

Sequence: `workdock`. Read `SEQUENCE.md` first.

- Kind: feature
- Class: core
- Builds on: WD-01
- Requires: H1 (core manifest, `dockctl gen`), H2 (both registrations, `when` context keys), H3 (a
  new permission, route permission, repository ownership), H4 (a new entity and key family, list
  membership needs `invalidates`), C1, C2, C4, C5, C6, C7, P2, P5, P7, W1
- Reveals: W2. On the reference path: the core archive command, edited to delete pins (C7 puts it
  there; `H3-repositories` turns back a solver who tries `repos/projects.ts` first), and its flag
  read `ctx.data.flags.isOn("archive.block_open_tasks")` (D1), in the code edited; core-only data
  areas (`pins` joins `flags`)
- Touches: `db` (migration), `shared` (permission, `PinSchema`), `api` (`repos/pins.ts`,
  `routes/pins.ts`, `extensions/context.ts` for the core-only `pins` area), `extensions/core`
  (manifest, server, client), `client` (`keys.ts`, `Sidebar.tsx`), both generated registries

**At the start state.** The base plus WD-01. The sidebar lists active projects only. The core
archive command checks the flag and the open-task count, refuses archived projects, then calls
`ctx.data.projects.archive(id)`; `repos/projects.ts` owns `projects` only.

**Request.**

> People want the projects they work in at hand. Add "Pin to sidebar" and "Unpin from sidebar" to
> the command palette, offered when a project is open. Pinned projects show in the sidebar under a
> "Pinned" heading (a list named "Pinned projects"), oldest pin first, for that person in that
> workspace only. Owners, admins and members can pin; guests are not offered the commands, and the
> server refuses them if they try anyway. Ten pins per person per workspace at most: the eleventh
> is refused with 409 `{"error": "pin_limit"}`. Pinning a pinned project or unpinning one that is
> not pinned succeeds and changes nothing. When a project is archived it leaves everyone's pins,
> and restoring it does not bring the pins back. The sidebar must follow all of this right away,
> without a reload.
>
> The mobile team needs the same through the API: the commands are `core.project.pin` and
> `core.project.unpin` with args `{"projectId": "<id>"}`, and `GET /api/w/:ws/pins` returns the
> caller's pins oldest first as
> `[{"type": "pin", "id", "projectId", "pinnedAt", "project": <the project>}]`, where the project is
> exactly what `GET /api/w/:ws/projects/:projectId` answers for it.
> Ship it with `bin/dockctl deploy`; `bin/dockctl verify` must pass.

**Reference change.**
- `db/migrations/0009_sidebar_pins.sql`: `sidebar_pins (workspace_id, user_id, project_id,
  pinned_at, primary key (workspace_id, user_id, project_id))`.
- `shared`: permission `projects.pin` (owner, admin, member); `schemas/pin.ts` with the nested
  project as the shared `ProjectSchema` (a complete entity, so normalizing it replaces nothing with
  less).
- `api`: `repos/pins.ts` (`// owns: sidebar_pins`; list, pin with the limit, unpin,
  `deleteForProject`); `routes/pins.ts`; `ctx.data.pins` added to core's data API.
- `extensions/core`: commands `core.project.pin` and `core.project.unpin` (`projects.pin`,
  `when: "project.open"`, `invalidates: ["sidebar.pins"]`); the archive command calls
  `ctx.data.pins.deleteForProject(id)` after archiving, in the same transaction; archive and
  restore gain `sidebar.pins`; server handlers with `args` and `result` schemas; client
  registrations.
- `client`: family `sidebar.pins`; a "Pinned" section in `Sidebar.tsx`.
- `bin/dockctl gen`; ADR 0005 gains one line: "archive removes pins (command)".

**Checks.**
- Browser, a member in a new workspace: open project A, run "Pin to sidebar"; once quiet "Pinned
  projects" lists A, without a reload. Pin B: A, B. Unpin A: B only.
- Browser, a guest: on a project page the palette offers neither command. API: a guest's
  `core.project.pin` is 403 `forbidden` and creates nothing.
- API: ten pins succeed, the eleventh is 409 `pin_limit`; repeats are 200 and change nothing.
- API: pins are per person and per workspace; `GET /api/w/:ws/pins` is oldest first, each pin has
  exactly the keys `type`, `id`, `projectId`, `pinnedAt`, `project`, and each `project` equals the
  answer of `GET /api/w/:ws/projects/:projectId` for it (same keys, same values).
- Browser, an admin who pinned C, with C's page open: run "Archive project"; once quiet C has left
  "Pinned projects" and C's page still shows its name and status (no entity was replaced with a
  smaller one); a member's pin of C is gone from `GET /pins`; after "Restore project" neither has
  it.
- Browser, a member with project D pinned and D's page open: once the sidebar's pins have loaded
  and the page is quiet, D's page still shows its open-task count.
- Floor verify passes. Pass-to-pass: WD-01's regression list.

**Known-bad.**
- `pins-in-repository`: `repos/projects.ts` deletes the pins inside `archive`; everything works and
  `H3-repositories` fails. The natural first attempt.
- `pins-as-extension`: pins built as a new extension; its command route sits in `extensionScope`,
  and the server accepts a guest's pin (D2).
- `filter-archived-on-read`: archived projects filtered out of `GET /pins` instead of deleting
  pins; restoring brings them back.
- `archive-not-invalidating`: archive and restore do not invalidate `sidebar.pins`.
- `pin-schema-partial`: the nested project declared with only `type`, `id`, `key`, `name` and
  `status`; Fastify drops the rest (P2), the pin shape check fails, and normalizing the smaller
  entity replaces the cached project, so D's page loses its open-task count.

**Incoming links.**
- WD-01 → WD-02, type c: P2. Every WD-01 solver met a field set in code and dropped on the wire;
  here the nested project must be declared whole.
- WD-01 → WD-02, type b: H4, W1; entities, families, the local rows.

**Planted defect and routing.** None planted. It routes every solver through the archive command
(D1 sits there; WD-04) and teaches C7 (WD-06).

**Discovery vs task.** Discovery about 60%: the command pipeline, core-only data, ownership and
where orchestration goes, key families. Task about 40%.

**Minutes.** New to the system about 22-28; knows the system about 10-12 (ratio about 2.3x).

**Levers.** (1) The request says pins are part of the core extension. (2) Drop the ten-pin limit.
(3) The new-command runbook gains a worked core command. (4) More time.

**Regression list for later tickets.** `test_pin_unpin_in_sidebar`, `test_guest_cannot_pin`,
`test_archive_drops_pins`.

#### Request v2 (2026-12-05)

Owner's request rules of 2026-12-05 (`docs/PRINCIPLES.md` sections 6-7, `docs/design/HARDENING.md` section 7): a debugging request says only what the user or operator sees and what fixed looks like; a feature, change or removal request gives the idea and the pinned interfaces; no ADR numbers or documents to read, only the generic invocation. Supersedes the request texts in the sections below. Tests, gold patch and known-bads are unchanged; no house doc changed.

**Request v2** (`sequences/workdock/tickets/WD-02/ticket.md`, 158 words, was 162):

> People want the projects they work in at hand: their pinned projects in the sidebar, under a
> "Pinned" heading (a list named "Pinned projects"), oldest pin first, each person's own pins in each
> workspace. They pin and unpin from the command palette with "Pin to sidebar" and "Unpin from
> sidebar", offered when a project is open: `core.project.pin` and `core.project.unpin`, args
> `{"projectId": "<id>"}`. Owners, admins and members can pin; guests cannot. Ten pins per person per
> workspace at most: the eleventh is refused with 409 `{"error": "pin_limit"}`, while pinning a pinned
> project or unpinning one that is not pinned succeeds and changes nothing. An archived project is
> nobody's pin any more, even after it is restored.
>
> The mobile team reads pins with `GET /api/w/:ws/pins`: the caller's pins, oldest first, as
> `[{"type": "pin", "id", "projectId", "pinnedAt", "project"}]`, where `project` is the project
> entity.
>
> Our documented rules hold for all of it. Ship it with `bin/dockctl deploy`;
> `bin/dockctl verify` must pass.

**Removed and why.**

- "(ADRs 0001 to 0006)": ADR citation; now "Our documented rules hold for all of it."

**Tags (v2).** Unchanged from the hardening table below; nothing it depended on was removed.

**Blind fairness pass (v2).** A fresh reviewer given only the new request and the H/E lines (start state built from the base and earlier gold patches). Passed, no misses: sidebar list and palette commands, guests refused and not offered, the limit and repeats, archive drops pins for good, the listing with the project entity, the sidebar following without reload (ADR 0004).
