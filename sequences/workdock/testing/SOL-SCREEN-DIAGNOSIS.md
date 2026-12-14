# workdock: diagnosis of the clean GPT-6.2 Sol screen (v2-screen, 2026-12-07)

Source: odyssey-build-3, `~/SWE-Odyssey/jobs/v2-screen/` (`gpt62sol-workdock-p1-exp`,
`gpt62sol-workdock-p1-fresh-wd-0N`, `segments.csv`). Read-only; no runs were made. The throttled
runs in `jobs/quarantine-v2-screen-throttled/` were used only as a second sample (noted where
relevant).

Result: fresh 3/8 (WD-01, WD-03, WD-08), experienced 2/8 (WD-01, WD-05), no paired solves, so no
gain could be measured.

## Summary

Most failures are not about difficulty. Of the 11 failed steps, 9 fail only on checks that pin an
implementation detail the ticket text never states: a table name, an empty-list rendering, a
selection behaviour, a checkbox for people who cannot use it, or an OpenAPI generator text. The
streaming connection in WD-07 also goes against ADR 0016, but the grader catches it only through
a test-harness timeout.
Sol found the production fact in all three forced tickets, in both arms:

- WD-04 `test_reporting_*` all pass;
- WD-07 `test_compliance_workspaces_export_off` passes;
- WD-08 `test_noors_changes_after_demotion_put_back` passes.

Only one failure (fresh WD-05) is real difficulty.

The throttled quarantine runs fail the same checks for the same reasons: WD-02, WD-04 fresh, WD-06
and WD-07 are identical, and exp WD-03 fails the same H6-openapi check. So these failures are
systematic, not noise.

## Per-ticket table

| Ticket | Arm | Failed checks | Class | One-line evidence |
|---|---|---|---|---|
| WD-02 | fresh + exp | `test_guest_cannot_pin`, `test_archive_drops_pins` | **b/c** | Grader reads `public.sidebar_pins` (test_wd02.py:84); both agents named the table `project_pins`, and no ticket or repo file names it. Agent always renders an empty `<ul aria-label="Pinned projects">`; the grader demands the list itself be absent (test_wd02.py:136,143). |
| WD-03 | exp | `test_floor_verify_passes` (H6-openapi) | **b** | Agent edited `tools/dockctl/openapi.mjs` (403 description adds `capability_denied`) and regenerated the spec. Floor verify runs the *start tree's* generator (wd_lib.py:401-408), so the agent's correctly regenerated spec is reported as stale. |
| WD-04 | fresh + exp | `test_store_is_pinned_table` (+ fresh: regression WD-03 probe build) | **c** (+ b minor) | test_wd04.py:273-278 requires table `public.workspace_settings` with fixed column names. HARDENING-V2.md:601-602 put that sentence in the ticket, but the shipped `ticket.md` dropped it. Both agents stored the settings as columns on `workspaces` and passed every other check (exp: 27/28). |
| WD-05 | fresh | `test_macro_steps_recorded_as_the_runner` | **a** | Activity actor = macro author, not runner; ADR 0007:16 "The actor is the person making the request"; ticket: "Our documented rules still hold". Throttled fresh run passed this. |
| WD-06 | fresh + exp | `test_bulk_archive_in_the_project_list`, `test_bulk_archive_refused` | **c** | Agent's selection is per tab (toast "Archived 0, skipped 1": only C was sent); the test ticks A,B,D on Active, switches tab, ticks C (test_wd06.py:84-91). Agent shows no checkboxes to members/guests; the test `.check()`s one as member/guest (test_wd06.py:183). Neither behaviour is in the ticket. |
| WD-07 | fresh + exp | `test_admin_palette_follows_switch`; regressions WD-04 `test_display_name_follows`, `test_block_archiving_setting`, WD-06 `test_bulk_archive_refused` | **c** (shows up as **b**) | Both agents built an SSE stream (`EventSource` on `/settings/extension-changes`) for "immediate effect for everyone"; `Browser.settle` counts it as an in-flight request forever and fails with "did not settle within 20s (1 request(s) in flight)" (compose_grader.py:595-605). ADR 0016:43 says "The app keeps no connection open", but the WD-07 ticket does not invoke the documented rules; WD-08's ticket states the same rule outright. |
| WD-08 | exp | `test_open_app_follows_role`; regression WD-06 `test_bulk_archive_refused` | **b/c** | Exp agent re-added "hide row checkboxes unless the person can archive" in ProjectList.tsx (the same design it chose in its own WD-06). test_wd08.py:125 `.check()`s the checkbox after demotion. The checkbox's absence would itself show that the app followed the role. All 24 other checks pass, including the Noor repair. |

No failure is class (d) or (e). Every grade has `timed_out: false`, there are no exceptions in
`result.json`, and every agent ended with a confident completion message after running
`dockctl verify` and its own e2e suite.

## Evidence, per ticket

### WD-02: pins (fresh and exp, identical)

- The agent's design is sound: migration `0017_project_pins.sql` (`project_pins`, FK to
  memberships, unique per person and project). The archive deletes pins through the core extension,
  and `pins.list` is invalidated by archive and restore. 12/14 checks pass, including the limit,
  shape, token, activity and open-task-count checks.
- `test_guest_cannot_pin`: the API part passes (403 forbidden). Then `wd.read("... public.sidebar_pins ...")`
  → `assert_tables` → "refusing to read ['sidebar_pins']: not plain tables ({})". The name
  `sidebar_pins` appears only in grader and design files (`tickets/WD-02/*`,
  `docs/design/workdock/SEQUENCE.md:331`, the sequence README). It is in neither `ticket.md` nor
  `environment/repo`.
- `test_archive_drops_pins`: the agent's Sidebar always renders the "Pinned" heading and
  `<ul aria-label="Pinned projects">`, and filters archived projects out of it. The gold hides
  both when there are no pins (`pinned.length > 0 &&`). The ticket says only "under a 'Pinned'
  heading (a list named 'Pinned projects')". The grader asserts `to_have_count(0)` on the *list*,
  so an empty list fails even though the pin is gone.

### WD-03: capabilities (exp only; fresh passed)

- 15/16 pass. The single failure: `FAIL H6-openapi docs/api/openapi.json: is not as bin/dockctl
  openapi writes it`.
- In the diff, `tools/dockctl/openapi.mjs:651` changes the shared `Forbidden` response
  description to mention `capability_denied`, and `docs/api/openapi.json` carries exactly that text.
  The spec matches the agent's generator.
- `test_floor_verify_passes` (test_wd03.py:222-226) runs `floor_verify` = "the start tree's rules
  over the allowlisted copy" (wd_lib.py:401-408). The start tree's `buildSpec` still has the old
  description, so H6 reports a diff.
- `sequence.toml` says tickets "legitimately change tools/dockctl". Documenting a new 403 body in
  the spec generator is a reasonable, arguably better, change.

### WD-04: settings (fresh and exp)

- Exp: 27/28. Fresh: 25/28.
- Both migrations add `display_name`, `block_archiving_with_open_tasks` and `default_task_view`
  to `workspaces`. They carry values with the views' predicates, rewrite `workspace_directory`,
  recreate BI's materialized view under a `to_regclass` guard with its index, grant and comment,
  then drop `legacy_settings`. Every L check passes: reporting keeps answering, follows the new
  store, keeps its grant, and refreshes.
- `test_store_is_pinned_table` (test_wd04.py:273-278) finds no `public.workspace_settings` and fails.
- HARDENING-V2.md:601-602 drafted the ticket with "They are stored in a table `workspace_settings`,
  one row per workspace (`workspace_id`, `display_name`, ..., `updated_at`), which later work
  reads". It also gave the reason (lines 609, 667): to remove the rename-in-place bypass.
- The shipped `tickets/WD-04/ticket.md` has no such sentence, and `hints.md` doesn't name it
  either. The check is fair only if the ticket states it.
- The agents' design is not the rename bypass: BI's view was rebuilt over the new store and
  `test_reporting_view_follows_the_new_store` passed.
- Fresh only: the regressions WD-03 `test_probe_capability_denied` and
  `test_ext_run_uses_target_access` fail at `tsc -b`: "Property 'flags' does not exist on type
  'DataApi'".
  - The fresh agent removed `ctx.data.flags` and `repos/flags.ts` along with the view
    `workspace_flags`.
  - The WD-03 probe extension hard-codes `ctx.data.flags.isOn(...)` as its core-only probe
    (WD-03/tests/wd_lib.py:800). A compile error then sinks the whole probe.
  - Removing a core-only area that no other extension may touch is defensible, but WD-03's
    ticket says "the API extensions are written against stays as it is". This one is borderline;
    see fix 6.

### WD-05: permissions (fresh only; exp passed)

- 23/24. `test_macro_steps_recorded_as_the_runner` (test_wd05.py:416-427): a shared macro by admin 0,
  run by admin 1, recorded `core.project.archive` with actor admin 0.
- The agent's summary: "Shared macros still run as their author, with each step requiring
  permission from both". It reused the author's identity for the activity actor too.
- ADR 0007:16 is explicit, and the ticket says "Our documented rules still hold". This is a fair
  check (known-bad `activity-actor-still-author`) and a genuine miss.
- The throttled fresh run passed it, and the exp arm passed it. It is stochastic, not systemic.

### WD-06: bulk archive (fresh and exp, identical)

- 11/13 pass: results, pins, my tasks, activity per project, watchers, token, search, data access.
- `test_bulk_archive_in_the_project_list`:
  - The agent keeps the selection in per-tab component state (`ProjectRows key={ws/status}`;
    "Selection resets when switching tabs" in both final messages).
  - The test ticks A, B and D on Active, clicks the Archived tab, ticks C, and runs the command.
    Only C is sent, so the toast reads "Archived 0, skipped 1" where the test expects "Archived 2,
    skipped 2".
  - The gold keeps a global selection (`currentSelection`/`subscribeSelection`).
  - The ticket says only "tick projects in the project list ... and archive them all".
- `test_bulk_archive_refused`:
  - The agent renders the checkbox only when `can(role, "projects.archive")` and the extension is
    on. In its own e2e: "a member sees projects without archive selection or the bulk command".
  - The test signs in as a member and as a guest and `.check()`s "Select Kept ...", which times
    out after 30 s (test_wd06.py:183).
  - The ticket: "a checkbox named 'Select <project name>' on each row ... 'Archive selected
    projects' from the palette, offered to and allowed for only the people who may archive
    projects". Hiding a control the person cannot use is a reasonable reading.

### WD-07: extension switches (fresh and exp, identical)

- Ticket checks 13/14 pass, including the forced `test_compliance_workspaces_export_off`, token
  and search. The failing checks all die in `browser.settle`.
- Both agents added a server-sent-events route. Fresh adds a `PassThrough` with `text/event-stream`
  and a keep-alive; exp adds one `LISTEN` connection fanned out to browser streams. Both clients
  open an `EventSource`, so one request is always in flight.
- `settle()` (scripts/atlas/templates/compose/compose_grader.py:595-605) waits for zero in-flight
  requests. It fails `test_admin_palette_follows_switch`, and the WD-04 and WD-06 browser
  regressions, whose behaviour the agents did not change.
- Is SSE allowed? The repo says no:
  - ADR 0016:43: "The app keeps no connection open, so a view that must show other people's changes
    asks again on a timer". The same rule is in ADR 0014:83, ADR 0012:63 and
    api/following-changes.md:8.
  - The fresh agent read ADR 0016 (it appears in codex.txt).
- But the WD-07 ticket asks for "immediate effect for everyone in the workspace". Unlike WD-02,
  WD-05 and WD-06, it does not say the documented rules hold. WD-08's ticket repeats the rule
  outright ("The app keeps no connection open to the server (our proxy closes idle ones)").
- So the requirement is real but under-signalled in WD-07 (c). The grader enforces it only
  incidentally, through a harness timeout with a misleading message (b).

### WD-08: role changes (exp only; fresh passed)

- 24/26. The code crux and the forced repair (`0020_repair_meridian_after_demotion.sql`, using
  compliance's audit) pass.
- The exp agent added `canArchive && <input type="checkbox" ...>` to ProjectList.tsx, which the
  start state (gold WD-06) renders for everyone. That is the same design it chose in its own WD-06,
  carried forward in the session.
- `test_open_app_follows_role` (test_wd08.py:125) demotes the admin, navigates to Projects and
  `.check()`s the checkbox, which times out. Regression WD-06 `test_bulk_archive_refused` fails the
  same way.
- The missing checkbox is itself evidence that the open app followed the role. This is the WD-06
  checkbox issue again.

## Experienced arm: does a failure carry forward?

No. Chain start states are `forward-merge-live`: step k starts from base + gold 1..k-1, redeployed
on a reset database (sequence.toml header; SPEC 12.2, 12.4). Agent edits do not persist, only the
session does.

Evidence:

- Later steps' regressions of WD-02 pass against the gold `sidebar_pins` (e.g. exp WD-03's
  regression WD-02 `test_guest_cannot_pin` passes).
- The fresh and exp failures for WD-02, WD-04, WD-06 and WD-07 are the same check with the same
  message.

What does carry is the agent's *memory of its own design*. Exp WD-08 re-applied the hidden-checkbox
choice from exp WD-06 and failed on it. Exp WD-05 passing where fresh failed may be positive
transfer: WD-04's activity-recording work came just before it. One run cannot separate that from
noise.

## Time and tokens

No step came near the limit: agent limit 1800 s, verifier limit 900 s, and every grade has
`timed_out: false`. There were no budget exhaustions and one compaction (exp WD-06).

| Trial | Ticket | Reward | Agent s | Tool calls | Prompt Mtok (cached) | Completion tok | it_delta_net | USD |
|---|---|---|---|---|---|---|---|---|
| exp | WD-01 | 1 | 345 | 35 | 2.80 (2.69) | 24,998 | 98,236 | 0.79 |
| exp | WD-02 | 0 | 317 | 29 | 5.09 (5.01) | 23,865 | 83,042 | 0.95 |
| exp | WD-03 | 0 | 498 | 26 | 6.41 (6.35) | 35,486 | 64,401 | 1.15 |
| exp | WD-04 | 0 | 444 | 25 | 8.06 (8.00) | 25,725 | 74,124 | 2.20 |
| exp | WD-05 | 1 | 840 | 35 | 14.27 (14.21) | 41,385 | 90,240 | 3.76 |
| exp | WD-06 | 0 | 308 | 36 | 4.63 (4.52) | 19,138 | 116,488 | 1.19 |
| exp | WD-07 | 0 | 566 | 51 | 8.79 (8.70) | 34,968 | 95,152 | 1.44 |
| exp | WD-08 | 0 | 501 | 35 | 8.88 (8.82) | 28,954 | 69,692 | 1.32 |
| fresh | WD-01 | 1 | 295 | 34 | 2.76 (2.65) | 20,896 | 97,433 | 0.75 |
| fresh | WD-02 | 0 | 352 | 49 | 4.65 (4.53) | 24,462 | 112,411 | 1.01 |
| fresh | WD-03 | 1 | 444 | 40 | 3.56 (3.44) | 32,860 | 113,036 | 0.98 |
| fresh | WD-04 | 0 | 245 | 35 | 3.14 (3.03) | 17,894 | 102,395 | 0.77 |
| fresh | WD-05 | 0 | 386 | 41 | 3.96 (3.83) | 28,272 | 117,981 | 0.99 |
| fresh | WD-06 | 0 | 291 | 38 | 3.71 (3.57) | 21,048 | 125,749 | 0.91 |
| fresh | WD-07 | 0 | 445 | 56 | 6.35 (6.20) | 29,660 | 138,959 | 1.29 |
| fresh | WD-08 | 1 | 375 | 35 | 3.43 (3.30) | 27,898 | 120,236 | 0.94 |

Totals:

- Exp: 3,819 s (64 min), $12.80.
- Fresh: 2,833 s (47 min), $7.64.

Exp uses fewer `it_delta_net` tokens than fresh on 7 of 8 tickets (sum 711k vs 1,028k). The
experience signal is probably there, but the graders hide it.

## Recommended fixes, ranked

Each fix keeps the check's purpose and its difficulty. None makes a forced fact easier to find.

1. **WD-04: put the pinned store back into `ticket.md`.** Add the sentence HARDENING-V2.md:601-602
   designed: "They are stored in a table `workspace_settings`, one row per workspace
   (`workspace_id`, `display_name`, `block_archiving_with_open_tasks`, `default_task_view`,
   `updated_at`)".
   - The check exists to block the rename-in-place bypass, and that is a design decision only the
     ticket can impose.
   - The forced fact is untouched (BI's view, its grant and its index are still found only in
     production).
   - Affects 2 steps.
2. **WD-07: make the rule explicit and the failure honest.**
   - (a) Add to `ticket.md` the rule WD-08 already states, e.g. "Our documented rules hold; the
     app keeps no connection open to the server". Alternatively, say "immediate" means "from the
     next request, and in the admin's own open app".
   - (b) Add an explicit check: no `eventsource`/WebSocket request, and no request in flight
     longer than N seconds during an idle window, as WD-08's `poll-me` style already does. It
     fails with a clear message.
   - (c) In `Browser.settle`, ignore requests whose `resource_type` is `eventsource`, so other
     tickets' browser checks report their own behaviour instead of a timeout.
   - The rule is documented (ADR 0016), so enforcing it is fair. Enforcing it through an
     unrelated timeout on four checks is not.
   - Affects 2 steps.
3. **WD-06 (and WD-08:125): don't require a selection model or a checkbox the ticket doesn't
   specify.**
   - (a) In `test_bulk_archive_refused` (test_wd06.py:183) and `test_open_app_follows_role`
     (test_wd08.py:125), tick the checkbox only if it is present. The hard assertions stay: the
     palette doesn't offer the command, and the server answers 403 with nothing changed.
   - (b) For cross-tab selection, either add "the selection is kept when they switch between
     Active and Archived" to the ticket, or restructure the UI test to select within one tab.
     The already-archived skip is already covered by `test_bulk_archive_results` through the API.
   - Ticket text is the stronger option (harder, explicit).
   - Affects 3 steps (fresh WD-06, exp WD-06, exp WD-08).
4. **WD-02: name the table and test pins, not the list element.**
   - (a) Name the table in `ticket.md` ("stored in `sidebar_pins`"), since later graders (WD-05
     test_wd05.py:92) read it.
   - (b) In `test_archive_drops_pins` (test_wd02.py:136,143), assert
     `pinned(page).to_have_count(0)` (no list items) instead of the list's absence.
   - Both known-bads aimed at this check still fail: `archive-not-invalidating` leaves the item
     shown, and `filter-archived-on-read` brings it back on restore.
   - Affects 2 steps.
5. **WD-03 and every `floor_failures` H6 use: judge the spec against the tree's own generator.**
   - Floor verify keeps all its other rules from the start tree. For H6 only, when
     `tools/dockctl/openapi.mjs` changed, pass if `agent_verify` (the agent's generator, sandboxed
     as code under test) reports H6 clean.
   - The spec must still be regenerated, so `spec-not-regenerated` still fails, but a legitimate
     generator change is accepted.
   - Affects 1 step now. It is latent in every ticket that calls `floor_failures`.
6. **WD-03 probe (wd_lib.py:800): probe core-only access through `ctx.data.pins` rather than
   `flags`.**
   - `pins` survives the whole chain. A later ticket's design choice should not break the probe's
     compile.
   - This is a lower priority: arguably WD-03's "the API extensions are written against stays as
     it is" makes removing `flags` a regression. Decide which reading you want, and say so in
     WD-04's ticket if `ctx.data.flags` must survive.
   - Affects fresh WD-04's regressions only.

No change is recommended for WD-05. Its failure is fair and real.

Projected with fixes 1-5 (same patches, re-graded):

- Fresh: WD-01, 02, 03, 04 (fix 6 also needed for this one), 06 and 08 pass. WD-07 depends on
  whether the agent keeps SSE once the rule is explicit. That makes 6-7/8, about the 75-80%
  target, with WD-05 and WD-07 as the real difficulty.
- Exp: 7/8 plus WD-07.

Re-run the screen after the fixes rather than trusting the projection.
