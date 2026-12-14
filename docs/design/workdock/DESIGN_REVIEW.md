# workdock: design review (revision 3)

The designer's own review of `docs/design/workdock/` against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md),
after the independent reviews `REVIEW-2.md` and `REVIEW-3.md` and the revisions they led to. It
applies the current rubric: a type-c link counts only if its failure is met on the earlier ticket's
reference path, and graders never run code the agent can modify; a trusted tool runs in isolation
(G4, PORTFOLIO rules 6 and 7). Citations are relative to `docs/design/workdock/` and were checked
with `uv run python scripts/qa/check_evidence.py docs/design/workdock/DESIGN_REVIEW.md --root docs/design/workdock`.

Required contents (fact ledger with what each revealing ticket's reference path meets, transfer map
with types, per-ticket fields, platform use) are present.

## Findings on revision 3

Criteria not listed (S1, S2, T1, T3, T4, T5, T7, T8, D2, D5, G1, P1) were judged severity 0.

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| S3 Facts are this system's | 1, uncertain | `SEQUENCE.md:397` "Still to settle in BUILD phase 1: B6 (a grading run's time at WD-08), and P2, P4, P5 and P8 on the" | Every P and B fact has a probe and a fallback; B1, B3 and B4 were measured by the platform, the rest are not. |
| S4 Pretraining test | 1 | `SEQUENCE.md:324` "P1, P2, P3, P4, P5, P7 general; P8 partly"; `tickets/WD-08.md:100` "From pretraining alone? Partly" | Platform facts are general; the late cruxes rest on `ext.run` and run-as-author macros, C7, the snapshot's location and the palette memo. WD-08's server half is general once found. |
| S5 One hard step | 1 | `tickets/WD-04.md:82` "keep-legacy-table: page, API and a migration that copies the values"; `tickets/WD-06.md:87` "core-capability-for-bulk-archive" | WD-04, WD-06 and WD-07 join a server change, a UI and a palette change, with many known-bads. Each has a lever that removes the UI part. |
| T2 Copy resistance | 1 | `SEQUENCE.md:543` "b (large share)"; `SEQUENCE.md:550` "the places WD-05 put the permission check" | WD-06 has a d, WD-08 a c met on WD-07's path. WD-05 rests on a b that costs a large share (the report names no endpoint; the escalation is the run-as-author context). WD-07's links are b and a; what breaks its copies is met in the ticket. |
| T6 Reveals are real | 1 | `tickets/WD-04.md:109` "New to the system about 25-30 (and a likely miss of D1)" | Links that depended on the order a solver works in are now typed b (WD-02 to WD-06, WD-03 to WD-05). D1, the gate fact, is read on WD-02's path, not failed. |
| D1 Discovery, not reasoning | 1 | `tickets/WD-06.md:113` "Discovery about 55%"; `tickets/WD-08.md:95` "Discovery about 55%" | Three tickets near half task work (ceiling about 2.2x); no algorithm, race or unclear request. |
| D3 Budget | 1 | `tickets/WD-04.md:109` "New to the system about 25-30"; `tickets/WD-07.md:104` "New to the system about 25-30" | Two tickets at the cap; `dockctl dev` removed the per-change rebuild. Screening and the levers settle it. |
| D4 Gate tickets | 1 | `tickets/WD-04.md:84` "cascade-drop: drop table legacy_settings cascade" | One gate ticket. P8's refusal names the view, and renaming the table into the new store is a valid way around D1, so WD-04 may screen as core. |
| G2 Determinism | 1 | `SEQUENCE.md:492` "Nothing depends on wall-clock time; the one" | No sleeps, no hook in the agent's code; `Browser.settle` is the platform's. WD-08's 15 s window catches any poll of 15 s or less; a slower poll added to a correct design passes by phase. |
| G3 Known-bads | 1 | `tickets/WD-08.md:73` "refetch-after-every-request: me refetched after each answer" | The likely fresh results and the pattern copies are listed for every late ticket; screening will show which paths fresh runs take. |
| G4 Trusted graders | 1 | `SEQUENCE.md:459` "Trusted tools run in isolation: they never import the agent's packages or read"; `SEQUENCE.md:473` "Nothing else enters: no" | Builds and floor verify run in a trusted checkout with allowlisted source; the agent's `verify` still runs where the deliverable is a rule (WD-01, WD-03, WD-05), as code under test judged on probes. A root agent can alter the image's toolchain (known limit). |
| P2 Overlap | 1 | `SEQUENCE.md:548` "items carry projectId, not id, or H4-entity-shape rejects them" | WD-04 has the portfolio's usual removal shape; WD-05 and WD-08 are authorization incidents by different mechanisms. |
| P3 Platform risk | 1 | `SEQUENCE.md:376` "at most two builds, API and browser checks, the regression lists) under 600 s at WD-08" | The platform provides everything the design uses; B6 is still to be timed. |

## Pattern copies of late tickets

| Ticket | Nearest reference copied | Result | Known-bad |
|---|---|---|---|
| WD-05 | WD-03's `ext.run` change (act with the member of the given context), extended to permissions, plus the generic root guard | Routes, the probe's run and a guest's own macro are refused; an admin's shared macro run by a guest still purges, because its context is the author's | `ctx-member-check` |
| WD-06 | The core archive command | Refused (core data); a capability made for it fails floor verify and the table check; dropping the core calls leaves pins and skips the rule | `copy-core-handler`, `core-capability-for-bulk-archive`, `repository-archive` |
| WD-07 | WD-04's settings change, or WD-05's check points | Stored but not enforced, or enforced from the snapshot | `stored-only`, `snapshot-switch` |
| WD-08 | WD-07's change, for roles | The server is right; the open app never asks for `me` | `copy-switch-fix` |

## Response to REVIEW-3

Revision 2 answered REVIEW-2; REVIEW-3 judged those answers. Its four severity-2 items, then the
severity-1 items this revision changed.

| Finding | REVIEW-3 severity | Evidence (revision 3) | Response |
|---|---|---|---|
| WD-05: the request hands over the macro path, and WD-03's `ext.run` copy plus the root guard is the reference | 2 | `tickets/WD-05.md:30` "The guest says they only ever used what the app offered them"; `tickets/WD-05.md:78` "ctx-member-check: the copy of WD-03's ext.run change (below) plus the root guard" | Fixed. The request no longer names an endpoint or the macro rule; it reports the symptom in a teammate's voice. Shared macros now run as their author (`ext.contextAs`), so checking the member of the context the dispatcher receives, which is what WD-03's change suggests, still lets a guest's run of an admin's shared macro through; the reference checks the person making the request. One sentence of the request states the outcome ("Nothing anyone runs may get more done than they could do themselves"), which the checks need (A1). |
| G4: the trusted build and floor verify can load agent code | 2 | `SEQUENCE.md:470` "The source allowlist."; `SEQUENCE.md:467` "never taken from the agent's tree"; `SEQUENCE.md:487` "--tables <trusted checkout>" | Fixed. Builds and floor verify run in a fresh trusted checkout of the start tree's tooling and configuration, with `node_modules` from the image's store; only allowlisted source files are copied in (no configuration, `.pnpmfile.cjs`, `node_modules` or `package.json` of the agent's); `vite build` names its config and sets PostCSS inline; floor verify is the checkout's `tools/dockctl` with the checkout's `typescript`, and its rules parse, never import. Probe trees use the same path. |
| WD-02: the nested project's shape | 2, uncertain | `tickets/WD-02.md:38` "where the project is"; `tickets/WD-02.md:65` "and each project equals the" | Fixed. The request states the nested project as exactly the project's own answer; the check compares them; `pin-schema-partial` fails it and the open-task-count browser check. |
| WD-06: a core-data capability only bulk-archive declares | 2, uncertain | `tickets/WD-06.md:71` "Data access unchanged: floor verify, which takes the capability names and the core-only areas"; `tickets/WD-06.md:87` "core-capability-for-bulk-archive" | Fixed. Floor verify takes capability names and core-only areas from the start tree (`--tables`), and the check compares the capability table with the start tree's; the variant is a known-bad. |
| T2, WD-07 and WD-08 | 1 | `SEQUENCE.md:550` "the places WD-05 put the permission check" | Agreed: WD-07's link is now typed b, not d. WD-08's c stands, weakened as REVIEW-3 says by WD-07's fix beside the roles. |
| D4, the renamed store | 1 | `tickets/WD-04.md:84` "cascade-drop: drop table legacy_settings cascade" | Agreed, and kept: a renamed table used as the new store is a correct solution that avoids D1. It is a reason WD-04 may screen as core, not a grader hole. |
| T6, order-dependent reveals | 1 | `SEQUENCE.md:543` "b (large share)" | Agreed: WD-03 to WD-05 and WD-02 to WD-06 are b now. |
| G4, browser results and the build hand-over | 1 | `SEQUENCE.md:486` "the driver stays in the grader"; `SEQUENCE.md:483` "The grader (root) copies" | Fixed: `cg.browser()` keeps the driver and results in the grader; the grader copies the build into a root-owned directory `nobody` can read but not change. |
| G1, WD-08 push designs | 1, uncertain | `tickets/WD-08.md:32` "the app keeps no connection open to the server; our proxy closes idle ones" | Fixed by stating the constraint, which rules out an event stream that would keep `Browser.settle` waiting. |
| G1, WD-05 macro setup | 1, uncertain | `tickets/WD-05.md:57` "Macros are written by the grader directly in the" | Fixed: graders write macros as the verifier. |
| P3, platform requirements already built | 1 | `SEQUENCE.md:397` "Still to settle in BUILD phase 1" | Fixed: the section is now "Platform use", with `cg.browser()`, `database_init`, `scratch_database()`, `COREPACK_HOME` and Playwright 1.65.2. |
| G2, a slow poll | 1 | `tickets/WD-08.md:62` "none during 15 s of idleness on an open page" | Agreed, kept at 1: a poll slower than 15 s added to a correct design passes by phase; it is not a wrong answer to the ticket. |
| S5 | 1 | `tickets/WD-06.md:87` "core-capability-for-bulk-archive" | Agreed, kept at 1 with levers. |

## Uncertain, and what settles it

| Item | Settled by |
|---|---|
| P2, P4, P5, P8 on the pinned versions | Probes in BUILD phase 1 |
| B6: a grading run under 600 s at WD-08 with two builds and Chromium | Time the WD-05 to WD-08 references with their regression lists |
| The trusted checkout plus allowlist builds every reference (no reference needs a file outside the allowlist) | Build each reference that way in BUILD phase 3 |
| WD-04 screens as gate (fresh 20-50%) | BUILD phase 5 |
| How often fresh runs take each listed wrong path | Screening trajectories, per known-bad |

## Transfer map, annotated

| Ticket | Incoming links (type) | Late-ticket test |
|---|---|---|
| WD-02 | WD-01: P2 (c), H4, W1 (b) | |
| WD-03 | WD-02: H1, H2 (b); WD-01: W1 (a) | |
| WD-04 | WD-02: D1 (b, the gate fact); WD-01: P2 (c), H4 (b); WD-03: W3 (a) | |
| WD-05 | WD-03: D10, W3 (b, large share), D2, D8 (b); WD-02: H2 (b) | b at a large share |
| WD-06 | WD-03 and WD-05: W3, W5 (d); WD-02: W2, C7 (b); WD-01: P2 (c), W1 (b); WD-04: W4 (b) | d and c present |
| WD-07 | WD-05 and WD-03: W5, D10 (b); WD-04: W4 (a, b); WD-01: W1 (b); WD-06: W6 (a) | b only; its copies fail on facts met in the ticket |
| WD-08 | WD-07: D4, D12 (c); WD-05: W5 (b); WD-06: W6 (a) | c present |

## Verdict

Accept. No severity-2 item remains; B6's timing, the pinned-version probes and the allowlisted
builds of every reference are settled in BUILD phases 1 and 3, and WD-04's class and the budget of
WD-04 and WD-07 by screening.
