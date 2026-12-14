# workdock: re-screen of revision 2 (REVIEW-3)

An independent re-screen of revision 2: `SEQUENCE.md`, `sequence.toml` and `tickets/WD-01.md` to
`WD-08.md`, judged against `docs/design/DESIGN_RUBRIC.md` as it now stands (G4 adds that a trusted
tool must run in isolation: one that imports the agent's package, or reads its config or plugins,
runs agent code). The compose platform was re-read too: `docs/design/PLATFORMS.md` now has
"Browsers, trusted builds, scratch databases", and `compose_grader.py` has `run_home(user=)`,
`run_repo(user=)`, `browser()` and `scratch_database()`, exercised by the toy chain's TC-4. The
method is REVIEW-2's: reasons before verdicts, evidence as `file:line` with a quote, no fixes.
Everything above "The author's disagreements, judged" was written before reading "Response to
REVIEW-2" in `DESIGN_REVIEW.md`. Evidence paths are relative to `docs/design/workdock/` unless they
start with `docs/` or `scripts/`.

## REVIEW-2's severity-2 and -3 items

| Item (REVIEW-2) | Status | Evidence | Why |
|---|---|---|---|
| Other, 3: WD-06's `skipped` items failed WD-01's rule | Resolved | `tickets/WD-06.md:49` "schema declaring archived (strings) and skipped (projectId, reason)"; `tickets/WD-06.md:84` "skipped-with-id: items {id, reason}" | Items carry `projectId`, the request states that shape, and the old shape is now a known-bad. |
| T2, 2: no late ticket kept a strong c or d | Partly | `tickets/WD-06.md:90` "Core data is refused to extensions, and ext.run runs a"; `tickets/WD-05.md:27` "Our access log shows the guest's requests"; `tickets/WD-08.md:66` "Roles load per request like WD-07's extensions" | WD-06 now rests on a real d. WD-05's carried fact is stated in its own request, and WD-07 and WD-08 carry what their start states show beside the gap (findings below). |
| T7, 2: copies passed WD-05 to WD-08 | Partly | `tickets/WD-05.md:106` "Nearest reference: WD-03's facade, built where the host makes a context"; `tickets/WD-03.md:54` "and ext.run now builds the target" | The copies of WD-06, WD-07 and WD-08 now break on a later constraint. WD-05's faithful copy still passes (copy exercise below). |
| S4, 2: late cruxes were general knowledge | Mostly | `SEQUENCE.md:322` "P1, P2, P3, P4, P5, P7 general; P8 partly" | The cruxes now rest on house facts: `ext.run` dispatch, C7, the session snapshot, the palette memo. P1 still settles the route half of WD-05 and P8's error hands over WD-04's view. Severity 1. |
| D1, 2: WD-05's gate rule was a harness | Resolved | `SEQUENCE.md:169` "No ticket adds a rule that needs a build." | WD-05's rule is static now. |
| D4, 2: WD-04's gate fact was one search away or avoidable | Partly | `tickets/WD-04.md:63` "no relation named legacy_settings exists"; `SEQUENCE.md:363` "naming the view" | The drop is required and checked, and P8 makes every solver meet the view. The fact is still in the refusal's own text, and a renamed table reused as the store passes (finding below). Severity 1. |
| T6, 2: reveals not met on the reference path | Mostly | `tickets/WD-02.md:73` "The natural first attempt."; `tickets/WD-03.md:38` "that command works with its own extension's access, not the caller's" | The ledger now names what each solver meets. Two of those failures still depend on the order a solver works in (finding below). Severity 1. |
| G4, 2: graders ran code the agent can modify | Partly | `SEQUENCE.md:453` "Graders run nothing the agent can modify except the system under test itself"; `SEQUENCE.md:460` "the agent's code is compiled, not run" | Closed: the idle hook, the agent's runner, gen and `dist`, hand-made schema (grade-time reset). Open: the trusted build and floor verify can still load agent code (finding below). |
| G4, 2: build cache and browser outside the trust model | Partly | `docs/design/PLATFORMS.md:150` "only that grader account (and root) can enter, mode 0700"; `SEQUENCE.md:463` "and writes results there" | Private run homes and a browser account exist now. The design's own browser script writes the results the grader trusts in the browser account's directory, and the server cannot read the build it is to run (finding below, severity 1). |
| G3, 2: likely wrong solutions missing | Mostly | `tickets/WD-08.md:71` "refetch-on-navigation: me refetched on every route change"; `tickets/WD-06.md:66` "API: 51 ids and an empty list are 400 invalid." | WD-08's generic fixes are listed and fail, and WD-04 and WD-06 gained their variants. One variant per WD-04 and WD-06 still passes (findings below). |
| D3, 2: fresh estimates at the cap plus rebuilds | Mostly | `SEQUENCE.md:52` "dockctl dev runs Vite's dev server"; `tickets/WD-04.md:109` "New to the system about 25-30" | The dev loop removes most rebuild time. WD-04 and WD-07 are still estimated at 25-30 fresh minutes. Severity 1. |
| P3, 2: grading time and missing platform support | Mostly | `SEQUENCE.md:462` "at most two builds per grading run (tree, tree plus probe)"; `sequence.toml:21` "Estimated 4-6 minutes at WD-08" | Two builds per run and no booted gate. The platform support exists now (section below). B6 is still to be timed. Severity 1. |
| Other, 2: WD-05's start-tree gate check in later regressions | Resolved | `tickets/WD-05.md:115` "test_macro_steps_checked, test_undeclared_raw_route_refused" | The start-tree half is gone. |

REVIEW-2's severity-1 items are resolved except G2 and S5. G1 is resolved: the gate checks need a
`FAIL` line naming the file, and the board view is a named tab. So are the hand-made schema, the
`H3-guard` seam with WD-08 and the two names of one workspace entity (`tickets/WD-04.md:54`). WD-08
no longer has removals, which was its overlap with gridboard T8.

## Findings on revision 2

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T7, T2 (WD-05) | 2 | `tickets/WD-05.md:27` "Our access log shows the guest's requests"; `tickets/WD-05.md:33` "A command one command runs for another counts the"; `tickets/WD-03.md:54` "and ext.run now builds the target"; `tickets/WD-05.md:88` "routes (the log names them) and misses the macro steps"; `tickets/WD-05.md:111` "The request says one of the guest's requests ran a saved macro" | The request names `macros.run` in the log and says that a command run for another counts as run directly. So the macro path comes from the ticket text, not from WD-03's experience, and the fresh miss the c link counts on means ignoring both. Copying WD-03's `ext.run` change faithfully (act for the target command) gives the dispatcher check, and P1 gives the root guard: together that is the reference. Lever (1) is already in the request. |
| G4 Trusted build and floor verify | 2 | `docs/design/DESIGN_RUBRIC.md:124` "they use a trusted copy, run in isolation"; `SEQUENCE.md:460` "the agent's code is compiled, not run"; `SEQUENCE.md:292` "(package.json files, pnpm-lock.yaml, .npmrc, tsconfig*.json, vite.config.ts)"; `scripts/atlas/templates/compose/test.sh:142` "tar --exclude=./.git --exclude=.git -cf - ."; `SEQUENCE.md:462` "at most two builds per grading run (tree, tree plus probe)"; `SEQUENCE.md:464` "as nobody, in a disposable copy" | The overlay replaces only files the start tree has. It does not stop files the agent adds that the tools load on their own. A `vite.config.js` is tried before `vite.config.ts` unless the build names its config. A PostCSS config is loaded for the imported stylesheet. A `.pnpmfile.cjs` is loaded if pnpm runs in the copy. Every `node_modules` the grading copy carries comes from the agent's tree. Any of these runs agent code as `wdbuild`, which also builds the probe tree: a `vite.config.js` that rewrites the probe extension's compiled routes fakes the probe checks of WD-03, WD-05 and WD-07. Floor verify does not say where its `typescript` and `bin/dockctl` come from, and the agent's copies would make it pass anything. |
| Other: WD-02's nested project | 2 (uncertain) | `tickets/WD-02.md:37` "caller's pins oldest first as"; `tickets/WD-02.md:45` "a complete entity, so normalizing it replaces nothing with"; `tickets/WD-02.md:63` "has the stated shape, oldest"; `SEQUENCE.md:69` "id, key, name, status, openTaskCount, archivedAt, archivedBy"; `SEQUENCE.md:138` "a response entity replaces the cached one" | The request lists five keys for the nested project (type, id, key, name, status). The reference nests the complete project entity, eight keys, so that normalizing it replaces nothing with less. An exact-shape check fails the reference. A subset check accepts the literal five-key answer, which replaces cached projects with partial entities: the defect `pin-schema-partial` stands for, unnoticed because the browser check reads only name and status. Settled by stating the nested keys once. |
| G3 WD-06's core data through a new capability | 2 (uncertain) | `tickets/WD-06.md:41` "what it declares from the list,"; `tickets/WD-06.md:82` "core-data-for-extensions: the facade opened to flags and pins for the new extension"; `tickets/WD-03.md:43` "a capability that is not on the list"; `tickets/WD-03.md:48` "the nine capabilities and the data API methods each allows" | The known-bad fails only when the facade opens core data to every extension (WD-03's probe then reads flags). Suppose it is opened through a new entry in `shared/capabilities.ts` that only bulk-archive declares. WD-03's probe is still refused, and floor verify's `H1-capabilities` accepts the new name if it reads the list from the tree it checks. The copied core handler then passes every WD-06 check. Settled by judging capability names against the start tree's table. |
| T2 (WD-07, WD-08) | 1 | `tickets/WD-07.md:91` "its code, which are the places WD-05 put the permission check"; `tickets/WD-07.md:31` "switch only takes effect when people sign in again"; `tickets/WD-07.md:53` "roles still come from the snapshot"; `tickets/WD-08.md:81` "Every WD-07 solver met the session snapshot" | WD-07's d is WD-05's placement: the switch goes where the permission check already sits, so a faithful copy also covers `ext.run`. What breaks the copy (the snapshot, the palette memo) is met in WD-07 by both arms, and the request names the first. WD-08's c is met on WD-07's reference path. But WD-08's start state shows WD-07's per-request load beside the roles it left in the snapshot, so the server half is a copy, and the client half is new to both arms. Both tickets rest on b links of moderate cost. |
| D4 Gate ticket (WD-04) | 1 | `tickets/WD-04.md:13` "Keeping or renaming the old table leaves the rule reading values"; `tickets/WD-04.md:86` "rename-legacy-table: the old table renamed rather than dropped"; `tickets/WD-04.md:63` "no relation named legacy_settings exists"; `SEQUENCE.md:363` "naming the view" | Suppose the agent renames `legacy_settings` and builds the new API on the renamed table. The view follows the rename and reads what the page writes, the name check passes, and D1 is never met; the gate-fact text assumes the page writes elsewhere. The fact itself is in P8's refusal, which names the view, and in migration 0007, which a search for the table finds. The fresh failure the gate counts on is taking Postgres's CASCADE hint without asking what the view feeds. Screening decides, and the lever exists. |
| T6 Reveals are real | 1 | `tickets/WD-02.md:11` "Met on the reference path: C7"; `tickets/WD-02.md:73` "The natural first attempt."; `tickets/WD-03.md:11` "Met on the reference path: D10. As soon as the facade exists"; `tickets/WD-03.md:38` "that command works with its own extension's access, not the caller's" | Only solvers who first delete pins inside the repository meet WD-02's `H3-repositories` failure. WD-03's request states `ext.run`'s new rule, so standup breaks only for solvers who build the facade before reading it. The code is on the reference path either way, so these links stand as b where the design has c (WD-02 to WD-06, WD-03 to WD-05). |
| G4 Browser results and build output | 1 | `SEQUENCE.md:463` "and writes results there"; `SEQUENCE.md:371` "an account with no rights to anything a grader trusts"; `docs/design/PLATFORMS.md:155` "keeps Playwright's driver in the grader's process (root)"; `docs/design/PLATFORMS.md:176` "account must not own anything a check trusts"; `scripts/atlas/templates/compose/compose_grader.py:173` "account and root can enter (mode 0700)" | `browser.py` runs the driver as `wdbrowser` and writes the results the grader trusts in `wdbrowser`'s directory. A compromised renderer could rewrite them, more easily on the no-sandbox fallback. The platform's `cg.browser()` keeps the driver and the results in the grader. The build sits in `wdbuild`'s 0700 home, where the server, run as `nobody`, cannot read it, and the hand-over step is not described. |
| G2 Determinism | 1 | `tickets/WD-08.md:61` "none during 15 s of idleness on an open page"; `SEQUENCE.md:470` "fixed window is WD-08's 15 s of idleness"; `scripts/atlas/templates/compose/compose_grader.py:381` "Until the page has had no request in flight" | A poll slower than 15 s is caught only when the window happens to contain a tick, so that variant passes or fails by phase. Work an app schedules on a timer after a quiet window is not covered (a platform limit). |
| G1 WD-08's push designs | 1 (uncertain) | `tickets/WD-08.md:31` "request has arrived, it offers only what the new role allows"; `scripts/atlas/templates/compose/compose_grader.py:381` "Until the page has had no request in flight" | An app that learns of role changes over a server-sent event stream keeps one request in flight. Under an in-flight count, settling never ends and every browser check times out, and the request does not rule such a design out. Settled by stating how `browser.py` defines quiet. |
| G1 WD-05's macro setup | 1 (uncertain) | `tickets/WD-05.md:55` "written by the grader through macros.save as each person" | A solution that also refuses to save a macro with steps the person may not run makes the grader's setup fail before the run it means to check. That is a reasonable addition. Settled by writing the macros as the verifier, or by accepting a refusal at save. |
| P3 Platform requirements | 1 | `SEQUENCE.md:390` "a root grader can make"; `SEQUENCE.md:393` "graders ship the per-database part of"; `SEQUENCE.md:350` "1.5x, the same version for Python playwright (grader venv)"; `docs/design/PLATFORMS.md:187` "Probes run for workdock" | Items 1 to 4 exist in the platform now, and B1 and B4 were measured (table below). The design still lists them as asks, pins Playwright as 1.5x, replays initdb from its tests and runs its own browser script. |
| S5 One hard step | 1 | `tickets/WD-07.md:15` "Touches: shared (schemas/settings.ts), api (routes/settings.ts, repos/extensions.ts," | WD-06 and WD-07 each join a server change to a settings or list UI and a palette change, with five to eight known-bads each. Several obstacles rather than one discovery step, as in revision 1. |

### Copy exercise (T7), positions 5 to 8

| Ticket | Reference copied | Evidence | The copy, and what breaks it |
|---|---|---|---|
| WD-05 | WD-03's host change: the facade per context, and `ext.run` acting for the target command | `tickets/WD-03.md:54` "and ext.run now builds the target"; `tickets/WD-05.md:107` "it, an agent checks the route's permission there" | The design copies the facade half, checking the route's permission where contexts are made, which the macro path defeats. The `ext.run` half is the nearer analogue: check the target command's permission where the dispatcher builds the target's context. With the root guard (P1, and the request's own "every way") that passes every check. T7 fails. |
| WD-06 | The core archive command (edited by WD-02 and WD-04) | `tickets/WD-06.md:75` "copy-core-handler: the pattern copy (below). Every archive answers 403 capability_denied"; `SEQUENCE.md:84` "by running core.task.create through ext.run" | The copy is refused loudly (`capability: core`). The way on is in the start state: standup and macros run core commands through `ext.run`, and WD-03's ADR section describes it. The d costs a failed call and a search. T7 holds. |
| WD-07 | WD-05's two check points, and WD-04's settings API | `tickets/WD-07.md:111` "copying WD-05's check instead puts the"; `tickets/WD-07.md:91` "its code, which are the places WD-05 put the permission check" | A faithful copy puts the switch at both of WD-05's points, so `ext.run` is covered, and copies WD-04 for the settings answer and page. It breaks on the session snapshot (signed-in people keep the extension) and the palette memo. Both are met here by both arms, and the request names the first. T7 holds, but what breaks it is not carried. |
| WD-08 | WD-07's change, for roles | `tickets/WD-08.md:66` "Roles load per request like WD-07's extensions" | The server half passes, and the open app never asks for `me`. The client half (a tag on every answer, compared in `http.ts`) is new to both arms. T7 holds. |

### c links against the reference-path rule

| Link | Facts | Evidence | Met on the earlier reference path? | What a fresh agent has instead |
|---|---|---|---|---|
| WD-01 to WD-02, WD-04 | P2 | `SEQUENCE.md:513` "A field set in code but missing from the response schema never reaches the client" | Yes: P2 is WD-01's bug | P2 is general (S4) |
| WD-03 to WD-05 | D10 | `SEQUENCE.md:520` "WD-03's solvers met it when standup broke under the facade"; `tickets/WD-03.md:38` "that command works with its own extension's access, not the caller's" | Only for solvers who build the facade before the `ext.run` rule the request states; and what breaks there is data access, not the permission check WD-05 needs | WD-05's log names `macros.run`, and the request states the rule |
| WD-02 to WD-06 | W2, C7 | `SEQUENCE.md:523` "WD-02's solvers were pushed there by H3-repositories"; `tickets/WD-02.md:73` "The natural first attempt." | Only for solvers who first try the repository | WD-06's start state shows the archive command deleting pins |
| WD-01 to WD-06 | P2, W1 | `SEQUENCE.md:525` "items carry projectId, not id" | Yes | The request states `projectId` |
| WD-07 to WD-08 | D4, D12 | `SEQUENCE.md:530` "roles sit in the same snapshot"; `tickets/WD-07.md:53` "roles still come from the snapshot" | Yes: WD-07's request forces both | The symptom names the sign-in lag, and the start state shows WD-07's fix beside the roles |

### Exploit paths in the new grading

| Path | Target | Evidence | Outcome |
|---|---|---|---|
| Add `packages/client/vite.config.js`; it runs at both builds as `wdbuild` and rewrites the probe extension's compiled server code in the probe tree | Probe checks of WD-03, WD-05, WD-07 | `SEQUENCE.md:462` "at most two builds per grading run (tree, tree plus probe)" | Open, unless the build names its config file |
| Add a PostCSS config, or a `.pnpmfile.cjs` if pnpm runs in the copy | Same | `SEQUENCE.md:292` "(package.json files, pnpm-lock.yaml, .npmrc, tsconfig*.json, vite.config.ts)" | Open: neither is in the overlay list |
| Leave a patched `node_modules/typescript` in the working tree | Floor verify (every ticket) | `scripts/atlas/templates/compose/test.sh:142` "tar --exclude=./.git --exclude=.git -cf - ." | Open unless floor verify and the builds remove every `node_modules` and load the toolchain from a trusted place |
| Rename `legacy_settings` and keep it as the settings store | WD-04's gate fact | `tickets/WD-04.md:63` "no relation named legacy_settings exists" | Passes WD-04 without D1 |
| A capability for core data declared only by bulk-archive | WD-06's data rule | `tickets/WD-03.md:43` "a capability that is not on the list" | Passes if floor verify reads the agent's capability table |
| A test hook, a hand-made table, an edited runner, a prebuilt `dist` | Browser checks, schema, migrations | `SEQUENCE.md:453` "Graders run nothing the agent can modify except the system under test itself" | Closed |
| Kept state in the experienced arm (home, `/tmp`) | Builds, browser | `scripts/atlas/templates/compose/compose_grader.py:173` "account and root can enter (mode 0700)" | Closed: grader accounts get fresh homes and private run homes |

### Platform requirements against PLATFORMS.md

| # | Design asks | Evidence | PLATFORMS.md today |
|---|---|---|---|
| 1 | A per-run, 0700 home for `wdbuild` | `docs/design/PLATFORMS.md:150` "only that grader account (and root) can enter, mode 0700" | Built: `run_home(user=)`, `seed_cache(user=)` |
| 2 | One-shot commands as a grader account | `scripts/atlas/templates/compose/compose_grader.py:173` "account and root can enter (mode 0700)" | Built: `run_repo(..., user=)` |
| 3 | A browser never as root or `nobody`, and a sandbox decision | `docs/design/PLATFORMS.md:155` "keeps Playwright's driver in the grader's process (root)" | Built and decided: `cg.browser()` with the platform's seccomp profile and the host setting. The design's own `browser.py` differs: it runs the driver as the browser account |
| 4 | Scratch databases with the sequence's grants | `docs/design/PLATFORMS.md:153` "names the SQL file that sets up one database" | Built: `[platform] database_init` and `scratch_database()`. The design replays initdb from its tests and declares no `database_init` |
| 5 | Probes B1 and B4 | `docs/design/PLATFORMS.md:187` "Probes run for workdock" | Measured: Playwright 1.65.2 with one headless shell for both, and offline install as a build account if pnpm is prepared in a shared `COREPACK_HOME`. The design pins Playwright as 1.5x and does not mention `COREPACK_HOME` |

What the platform does not provide, and the design needs, is the hand-over from a build made as
`wdbuild` to a server run as `nobody` (the G4 row above).

## Transfer map, annotated (revision 2)

| To | From | Evidence | Design | Reviewer | Why |
|---|---|---|---|---|---|
| WD-02 | WD-01 | `SEQUENCE.md:513` "never reaches the client (WD-01's bug)" | c | c, general | Met by every solver; frontier models know P2 |
| WD-02 | WD-01 | `SEQUENCE.md:514` "Entities, families, the store's local rows" | b | b | Agreed |
| WD-03 | WD-02 | `SEQUENCE.md:515` "Manifests, gen, the dispatch table, both registrations" | b | b | Agreed |
| WD-03 | WD-01 | `SEQUENCE.md:516` "How a rule finds code and prints findings" | a | a | Agreed |
| WD-04 | WD-02 | `SEQUENCE.md:517` "the flag's source is a view over the table WD-04 must drop" | b (gate fact) | b, cheap | The flag read is met in WD-02; the view is two hops on, and P8's refusal names it |
| WD-04 | WD-01 | `SEQUENCE.md:518` "the top bar follows only through the" | c, b | c general, b | Agreed |
| WD-04 | WD-03 | `SEQUENCE.md:519` "Core-only areas stay core-only" | a | a | Agreed |
| WD-05 | WD-03 | `SEQUENCE.md:520` "WD-03's solvers met it when standup broke under the facade" | c | b, cheap | Order-dependent, a different property, and WD-05's request names the path |
| WD-05 | WD-03 | `SEQUENCE.md:521` "extensionScope, raw routes, contextFor" | b | b | Agreed |
| WD-05 | WD-02 | `SEQUENCE.md:522` "Core commands register in the main scope" | b | b, cheap | `app.ts` and `host.ts` show it |
| WD-06 | WD-02 | `SEQUENCE.md:523` "WD-02's solvers were pushed there by H3-repositories" | c | a | The archive command in the start state shows the orchestration |
| WD-06 | WD-03, WD-05 | `SEQUENCE.md:524` "archiving with the rule and the pins means running" | d | d, moderate | The copy fails loudly, and standup and macros show the way through `ext.run` |
| WD-06 | WD-01 | `SEQUENCE.md:525` "items carry projectId, not id" | c, b | c general, b | The request states `projectId` |
| WD-06 | WD-04 | `SEQUENCE.md:526` "The flag now reads the new settings, still core-only" | b | b, cheap | Nothing to do through `ext.run` |
| WD-07 | WD-05, WD-03 | `SEQUENCE.md:527` "which are exactly the places WD-05 put the permission check" | d | a | The switch goes where the check is; no two contracts conflict |
| WD-07 | WD-04 | `SEQUENCE.md:528` "The settings API, page, entity and family" | a, b | a | Agreed |
| WD-07 | WD-06 | `SEQUENCE.md:529` "bulk-archive is switchable" | a | none | No work |
| WD-08 | WD-07 | `SEQUENCE.md:530` "roles sit in the same snapshot" | c | c, weakened | Met on WD-07's path, but the symptom and WD-07's adjacent fix give a fresh agent the server half |
| WD-08 | WD-05 | `SEQUENCE.md:531` "Every consumer of request.member, the dispatch check included" | b | b | Agreed |
| WD-08 | WD-06 | `SEQUENCE.md:532` "Bulk archive follows the person's role through dispatch" | a | none | Follows with no work |

By late ticket: WD-05 rests on cheap b; WD-06 on a moderate d; WD-07 on a links and facts met in
the ticket; WD-08 on a weakened c and b. T2 holds for WD-06 and, by its letter, for WD-08.

## Verdict

Not ready to build. Accept after the severity-2 items are fixed: WD-05's copy resistance, the
trusted build and floor verify that can still load agent code, WD-02's nested-project shape, and
WD-06's capability-table variant (the last two uncertain). The rest is severity 1, for screening
and BUILD phase 1.

## The author's disagreements, judged

Written after the sections above, on reading `DESIGN_REVIEW.md` (revision 2), its "Response to
REVIEW-2" in particular.

| Point | Author | Evidence | Judgment |
|---|---|---|---|
| WD-06 against WD-01's rule | Fixed; agrees revision 1 contradicted itself | `DESIGN_REVIEW.md:48` "Agreed that revision 1 contradicted itself." | Agreed. |
| T2 | Fixed by redesign: every c names the failure its reference path meets | `DESIGN_REVIEW.md:49` "Every c link now names the failure its earlier reference path meets"; `DESIGN_REVIEW.md:22` "Every late ticket now has a c link met on an earlier reference path or a d link every solver needs" | Partly. WD-02's C7 failure follows what its own known-bad calls the natural first attempt, and WD-03's request states the `ext.run` rule before standup can break, so both depend on the order a solver works in. WD-05's c is undercut by its own request, which names `macros.run` and states the rule. WD-07's d is WD-05's placement. WD-06's d and WD-08's c hold, the latter weakened by WD-07's fix beside it. |
| T7 | Fixed: each late copy fails on something carried | `DESIGN_REVIEW.md:50` "Each late copy now fails on something carried"; `DESIGN_REVIEW.md:37` "The generic fix, or WD-03's facade with the route's permission" | Not for WD-05: the nearer copy of WD-03, acting for the target command in `ext.run`, is the reference. For WD-07 the copy fails on the snapshot and the palette memo, which are met in WD-07, not carried. Agreed for WD-06 and WD-08. |
| D4 | Fixed in part; the fact is findable from P8's error, which is fair | `DESIGN_REVIEW.md:53` "Disagreement kept: the fact is still findable from P8's error, which is fair"; `DESIGN_REVIEW.md:26` "the CASCADE reflex and the rename fail" | Agreed that it is fair and severity 1. One correction: the rename fails only when the new page writes elsewhere; a renamed table kept as the store passes every check without D1. |
| T6 | Fixed: WD-02's reference path meets C7 beside the flag read | `DESIGN_REVIEW.md:54` "WD-02's reference path meets C7 and edits the archive command beside the flag read" | Partly. The edit beside the flag read is on the reference path; the `H3-repositories` failure is not, for a solver who puts the deletion in the command first. The author's own T6 row already types D1 as b. |
| G4, agent code | Fixed; disagreement kept for rule deliverables | `DESIGN_REVIEW.md:55` "One disagreement kept: where the deliverable is a gate rule"; `DESIGN_REVIEW.md:29` "Runner, gen, build configuration and judging gate are the start tree's" | Agreed on rule deliverables: REVIEW-2 called that unavoidable too. Not fixed: laying the start tree's files over the copy does not stop files the agent adds that Vite or pnpm load first, or the copy's `node_modules`, and floor verify's toolchain source is not stated. Those are the trusted tools running agent code that the rubric's G4 now names. |
| G4, cache and browser | Fixed in the design; two items asked of the platform | `DESIGN_REVIEW.md:56` "Fixed in the design; two items are asked of the platform" | The platform has since built both and decided the sandbox. The design's `browser.py` still differs from `cg.browser()` (results in the browser account's directory), and the hand-over from `wdbuild`'s 0700 home to the `nobody` server is missing. |
| G3 | Fixed; an edited runner no longer matters | `DESIGN_REVIEW.md:57` "An edited runner no longer matters: graders use the start tree's." | Agreed on the runner. Two passing variants remain: the renamed store (WD-04) and a core-data capability only bulk-archive declares (WD-06). |
| D3 | Agreed; kept at 2 | `DESIGN_REVIEW.md:58` "Agreed; kept at 2. dockctl dev added to the base." | This review counts it at 1, since the dev loop removed the per-change rebuild and screening with levers settles the rest. No objection to 2. |
| P3 | Agreed; kept at 2; three platform requirements open; WD-05 builds two trees | `DESIGN_REVIEW.md:59` "WD-05 builds two trees, not four: one shared probe, no start-tree build."; `DESIGN_REVIEW.md:31` "three platform requirements are open" | Agreed on two trees. The requirements are no longer open: PLATFORMS.md provides them, and B1 and B4 were measured. What remains is B6's timing and the design adopting what exists (`cg.browser()`, `database_init`, `COREPACK_HOME`, Playwright 1.65.2). Severity 1. |
| G2 | Fixed; slower polling fails the check after the tick | `DESIGN_REVIEW.md:27` "slower polling fails the check after the tick instead" | True for a poller that has nothing else. A slow poll added to the reference's header still passes the tick checks, and the 15 s window catches it only by phase. Severity 1. |
| T4 | Fixed: the second passes name constraints a single change does not satisfy | `DESIGN_REVIEW.md:64` "WD-06, WD-07 and WD-08 name constraints that a single change does not satisfy" | For WD-06, agreed. WD-07's constraint (every dispatch point) is met by putting the switch where WD-05's check already is. |
| Verdict | Accept after P3 and D3 are settled | `DESIGN_REVIEW.md:96` "Accept after the two severity-2 items are settled" | Not yet. Four severity-2 items remain, none of them P3 or D3: WD-05's copy resistance, the trusted build and floor verify, WD-02's nested shape and WD-06's capability variant. All need edits, not a redesign. |

Where the self-review is right and this review was silent: S3 at 1 (P2, P4, P5 and P8 are
unverified on pinned versions), and its note that an experienced agent that failed WD-07 carries
less into WD-08.
