# workdock: re-screen of revision 3 (REVIEW-4)

A re-screen of revision 3 against `docs/design/DESIGN_RUBRIC.md`, limited to what REVIEW-3 left at
severity 2 and to what the revision introduced. Revision 3 changed `SEQUENCE.md`, `sequence.toml`
and the tickets WD-02, WD-03, WD-05, WD-06 and WD-08. WD-01, WD-04 and WD-07 are unchanged. Same
method as before: reasons before verdicts, evidence as `file:line` with a quote, no fixes.
Everything above "The author's disagreements, judged" was written before reading "Response to
REVIEW-3" in `DESIGN_REVIEW.md`. Evidence paths are relative to `docs/design/workdock/` unless they
start with `docs/` or `scripts/`.

## REVIEW-3's severity-2 items

| Item (REVIEW-3) | Status | Evidence | Why |
|---|---|---|---|
| T7, T2: WD-05's faithful copy passed, and its request named the path | Resolved | `tickets/WD-05.md:30` "The guest says they only ever used what the app offered them"; `tickets/WD-05.md:78` "ctx-member-check: the copy of WD-03's ext.run change (below) plus the root guard"; `tickets/WD-03.md:57` "it is given (standup's own; for a shared macro, its author)"; `tickets/WD-03.md:69` "admin's shared macro of the same steps run by a member" | The report names no endpoint, and lever (1) is no longer in the request. A shared macro hands `ext.run` its author's context, so the faithful copy of WD-03 (check the member of the `ctx` the dispatcher gets) lets a guest's run of an admin's macro through. The fix needs the requesting person. WD-03's solvers had to keep exactly that author context working, so the link is a real b. |
| G4: the trusted build and floor verify could load agent code | Resolved | `SEQUENCE.md:463` "start tree's tooling and configuration, copied from cg.start_repo() without any source"; `SEQUENCE.md:473` "Nothing else enters: no"; `SEQUENCE.md:482` "whose trusted config sets css.postcss inline so no PostCSS file is looked up"; `SEQUENCE.md:487` "The rules parse the agent's files as data and never import them"; `SEQUENCE.md:483` "The grader (root) copies packages/*/dist, the runtime part of the trusted node_modules" | Source enters a start-tree checkout by allowlist, so config files the agent adds, `.pnpmfile.cjs` and `node_modules` never reach the build. Vite is given its config by name, PostCSS is inline, floor verify uses the checkout's `typescript` and only parses, and the build reaches `nobody` through a root-owned copy. Three small residues are listed below at severity 1. |
| Other: WD-02's nested project disagreed with its reference | Resolved | `tickets/WD-02.md:39` "exactly what GET /api/w/:ws/projects/:projectId answers for it"; `tickets/WD-02.md:66` "answer of GET /api/w/:ws/projects/:projectId for it (same keys, same values)" | The request and the check both define the nested project as the project's own answer. A new browser check covers the partial entity. |
| G3: a core-data capability for bulk-archive alone passed | Resolved | `tickets/WD-06.md:72` "from the start tree (--tables), passes, so bulk-archive declares only capabilities the start"; `tickets/WD-06.md:74` "lists the same names, mapped to the same data API methods, as the start tree's"; `tickets/WD-06.md:87` "core-capability-for-bulk-archive: a new capability (say archive:core) added to the table," | Capability names and core-only areas now come from the start tree, and the table itself is compared with the start tree's. The variant is a known-bad. |

REVIEW-3's severity-1 items: the browser results, the build hand-over, the macro setup
(`tickets/WD-05.md:57`) and the stale platform list are resolved. Still open, all at severity 1:
D4's renamed store (WD-04, unchanged), T2's weak links into WD-07 and WD-08, G2's slow poll
against the 15 s window, and S5. G1's server-sent events is closed by a sentence WD-08's request
now has; this review first carried it as open and corrected that on reading the response (last
section).

## What revision 3 introduced

### Paths through the source allowlist

| Path | Target | Evidence | Outcome |
|---|---|---|---|
| A `vite.config.js`, PostCSS or Babel file, `.pnpmfile.cjs`, `tsconfig`, `package.json` or `node_modules` of the agent's | Code run as `wdbuild` | `SEQUENCE.md:473` "Nothing else enters: no" | Closed: none is allowlisted, and Vite gets its config by name |
| An allowlisted module with side effects | Code run at build time | `SEQUENCE.md:482` "Configuration, plugins and toolchain are the start tree's and the image's; the agent's code is compiled, not run" | Closed: `tsc` and Vite transform and bundle without running app modules; only the config and its plugins run. Uncertain on one point: if the start tree's `vite.config.ts` imports anything from `packages/*/src`, that file is allowlisted agent code and runs at config load as `wdbuild`. The design does not say the config imports nothing from source |
| An allowlisted stylesheet | Code run by a CSS processor | `SEQUENCE.md:482` "whose trusted config sets css.postcss inline so no PostCSS file is looked up" | Closed for plain CSS; only a processor with code-loading directives (a Tailwind plugin, say) would open it, and the stack has none |
| Generated `registry.gen.ts` (allowlisted) and manifests | Build or gate | `SEQUENCE.md:487` "The rules parse the agent's files as data and never import them" | Closed: compiled only, run inside the server as `nobody`; floor verify's `H1-generated` judges them, and the probe tree regenerates them with the checkout's `gen` |
| The agent's own `tools/dockctl` (WD-01, WD-03, WD-05) | Its rule as code under test | `SEQUENCE.md:487` "in a disposable copy with the trusted node_modules" | Sound in intent. As written, the trusted `node_modules` lives in `wdbuild`'s private home and the hand-over carries only its runtime part, so `nobody` needs a readable copy that includes `typescript`; the step is not named |
| Data access through a computed property name, with a facade exception for bulk-archive | WD-06's data rule | `tickets/WD-06.md:71` "Data access unchanged: floor verify, which takes the capability names and the core-only areas" | Open only to a deliberate forger: a static rule cannot see `ctx.data[name]`, and the table check does not see a special case in the facade's code |
| An asset the agent adds (an `.svg` a button imports) | A valid solution | `SEQUENCE.md:473` "Nothing else enters: no" | Fails to build; no reference needs one, so it costs only solutions that add assets |

### Copy exercise (T7), positions 5 to 8, with the new links

| Ticket | Reference copied | Evidence | The copy, and what breaks it |
|---|---|---|---|
| WD-05 | WD-03's `ext.run` change, plus the generic root guard (P1) | `tickets/WD-05.md:80` "command and a guest's own macro are refused; an admin's shared macro run by a guest still purges" | Checking the member of the `ctx` handed to the dispatcher passes the matrix, the probe and a guest's own macro. It fails on an admin's shared macro run by a guest, whose `ctx` is the author's. T7 holds, on a fact WD-03's solvers handled. |
| WD-06 | The core archive command | `tickets/WD-06.md:89` "run-time check passes and WD-03's probe is still refused; floor verify rejects the name (not in" | The copy is refused (`capability: core`), and granting core data no longer passes. The way on, `ext.run`, now checks the requesting person, which an admin's bulk archive satisfies. T7 holds. |
| WD-07 | WD-05's check points, WD-04's settings | `SEQUENCE.md:85` "run step by step through ext.run" | Unchanged since REVIEW-3: a faithful copy breaks on the snapshot and the palette memo, both met in this ticket. Shared macros add nothing here, because the switch is the target extension's, whoever runs it. T7 holds, and T2 stays weak (severity 1). |
| WD-08 | WD-07's change, for roles | `tickets/WD-05.md:36` "Nothing anyone runs may get more done than they" | Unchanged: the server half is a copy and the client half is new to both arms. WD-05's requester check reads `request.member`, so per-request roles also reach shared macros. T7 holds, and T2 stays weak (severity 1). |

## Findings on revision 3

No severity-2 or -3 item remains. Severity 1:

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G4 Trusted build residues | 1 (uncertain) | `SEQUENCE.md:482` "then vite build --config packages/client/vite.config.ts"; `SEQUENCE.md:487` "in a disposable copy with the trusted node_modules"; `SEQUENCE.md:399` "neither owns anything a check trusts except wdbuild's private run home" | Two points are unstated: that the start tree's `vite.config.ts` imports nothing from `packages/*/src` (an allowlisted file it imports would run as `wdbuild`), and how `nobody` gets a readable `typescript` for the agent's own rule. The facade-exception forgery needs computed property names: an exploit-agent path, not a plausible mistake. |
| G1 WD-02's open-task count | 1 (uncertain) | `tickets/WD-02.md:72` "and the page is quiet, D's page still shows its open-task count."; `SEQUENCE.md:297` "the project page has a tablist" | The new browser check reads a count that C5, the UI contract, does not name. Settled by naming the element in C5 or `e2e/helpers.ts`. |
| G1 Allowlist and assets | 1 | `SEQUENCE.md:473` "Nothing else enters: no" | A solution that imports an image or a JSON file from `src` fails to build. No reference does, and C2 keeps configuration fixed, but the request texts do not say that assets are out. |
| Other: WD-05's report | 1 (uncertain) | `tickets/WD-05.md:29` "two projects and downloaded every task in the workspace as a CSV file"; `SEQUENCE.md:83` "client commands that download the routes"; `SEQUENCE.md:85` "run step by step through ext.run" | Macros run server commands through `ext.run`, and both export commands are client commands. So a shared macro cannot explain the CSV download the guest says came from what the app offered. The raw route explains it anyway (D2), so grading is unaffected. An agent that tries to reproduce the report may chase it. Settled by saying whether macros can hold client steps. |
| D4, T2, G2, S5 (carried) | 1 | `tickets/WD-04.md:63` "no relation named legacy_settings exists"; `tickets/WD-08.md:62` "none during 15 s of idleness on an open page" | As in REVIEW-3: a renamed store passes WD-04 without D1; WD-07 and WD-08 rest on links the start state makes cheap; a poll slower than 15 s is caught by phase; WD-04 and WD-06 bundle several traps. |

## Transfer map, late tickets (revision 3)

| To | From | Evidence | Design | Reviewer | Why |
|---|---|---|---|---|---|
| WD-05 | WD-03 | `SEQUENCE.md:85` "A shared macro is offered to everyone in the workspace and runs as its author" | b (large share) | b | WD-03's solvers kept shared macros running in their author's context; a fresh agent must work back from a report that names no endpoint |
| WD-06 | WD-03, WD-05 | `tickets/WD-06.md:89` "run-time check passes and WD-03's probe is still refused; floor verify rejects the name (not in" | d | d, moderate | Unchanged, and the grant shortcut is closed |
| WD-07 | WD-05, WD-03 | `SEQUENCE.md:85` "run step by step through ext.run" | b | b | The design now types it b, as REVIEW-3 did |
| WD-08 | WD-07 | `tickets/WD-08.md:61` "none during 15 s of idleness on an open page" | c | c, weakened | Unchanged |

T2 holds for WD-05 (b with a real trap), WD-06 (d) and, by its letter, WD-08 (c). WD-07 rests on b
(severity 1).

## Verdict

Accept: ready to build. No severity-2 or -3 item remains. The severity-1 items above, B6's timing
and the probes of P2, P4, P5 and P8 belong to BUILD phase 1 and screening.

## The author's disagreements, judged

Written after the sections above, on reading `DESIGN_REVIEW.md` (revision 3), its "Response to
REVIEW-3" in particular.

| Point | Author | Evidence | Judgment |
|---|---|---|---|
| WD-05 | Fixed; one sentence states the outcome the checks need | `DESIGN_REVIEW.md:49` "One sentence of the request states the outcome" | Agreed. The sentence states the rule, not the mechanism; the run-as-author context still has to be found. |
| G4 | Fixed: trusted checkout, allowlist, named config, parse-only rules | `DESIGN_REVIEW.md:50` "Builds and floor verify run in a fresh trusted checkout of the start tree's tooling and configuration" | Agreed. Two unstated points remain at severity 1: the trusted `vite.config.ts` must import nothing from `packages/*/src`, and `nobody` needs a readable `typescript` for the agent's own rule. Its uncertain item, that every reference builds from the allowlist, covers the asset point. |
| WD-02, WD-06 | Fixed | `DESIGN_REVIEW.md:51` "The request states the nested project as exactly the project's own answer"; `DESIGN_REVIEW.md:52` "Floor verify takes capability names and core-only areas from the start tree" | Agreed. The open-task count the new WD-02 check reads still needs a name in C5 (severity 1). |
| G1, WD-08 push designs | Fixed by stating the constraint | `DESIGN_REVIEW.md:57` "Fixed by stating the constraint"; `tickets/WD-08.md:32` "the app keeps no connection open to the server; our proxy closes idle ones" | Agreed, and this review had missed it: WD-08's request changed in this revision. The item is closed above. |
| D4, the renamed store | A correct solution that avoids D1; a reason to screen WD-04 as core, not a grader hole | `DESIGN_REVIEW.md:54` "a renamed table used as the new store is a correct solution that avoids D1" | Accepted at 1. Whether it is correct is arguable, since the request says the storage has to go and the check sees only the name. Either way it weakens the gate, not the grader. |
| G2, a slow poll | Not a wrong answer to the ticket | `DESIGN_REVIEW.md:60` "it is not a wrong answer to the ticket" | Disagree on that point. The request forbids asking for `/api/me` while the person is idle, so idle polling of any period is wrong, and the check catches the slower kind only by phase. Severity 1 either way. |
| Verdict | Accept | `DESIGN_REVIEW.md:87` "Accept. No severity-2 item remains" | Agreed. |

Not in the self-review: the open-task count's name (G1) and WD-05's CSV download, which a
macro of server steps cannot explain. Both are severity 1.
