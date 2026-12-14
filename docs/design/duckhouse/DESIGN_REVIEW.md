# duckhouse: design review (revision 3)

Review of `docs/design/duckhouse/` against [DESIGN_RUBRIC.md](../DESIGN_RUBRIC.md), after the
independent re-screen in `REVIEW-3.md` and the coordinator's notes (P22 probed; `reset = []`
allowed; scratch databases and grader-only build areas offered). This is the designer's own review,
anchored on the design's reasoning; an independent reviewer should repeat it before the build. Paths
are relative to the repository root. "Response to REVIEW-3" (below) replaces "Response to REVIEW-2",
whose items revision 3 either keeps or supersedes.

Required contents: the fact ledger with kinds, where each fact is found and the ticket whose
reference path meets it (`SEQUENCE.md`, "Fact ledger"); the transfer map with fact ids, link types
and why the carried knowledge is not in the start state ("Transfer map"); per ticket kind, class,
builds on, requires, reveals, touches, planted defect and routing, checks, known-bads, incoming
links, discovery estimate, minutes and levers (`tickets/DH-01.md` to `DH-08.md`).

Platform facts P1-P13, P16, P19 and P20 were probed locally (duckdb 1.5.5, dbt-core 1.11.17,
dbt-duckdb 1.11.1, macOS arm64, local files, no Docker). P22 was probed on the build box for a bind
mount (`PROBES.md`). P23 (the same for named volumes) and P24 (`dbt parse` runs no agent code) are
unverified; P17 is general knowledge. P21 (load stamps) is no longer used.

## What changed in revision 3

- **DH-06** keeps its subject (MRR in the close) but its request no longer mentions open months, and
  DH-01 now pins its report: `mart_finance__mrr_monthly` has exactly the rows of `mtr_mrr`. Both
  copies (DH-02's adjustment; revenue's close-in-mart layout, in full) fail DH-01's regressions.
  The base `H5-close` rule requires `dh_close_reconciles` on every reader of an `int_*__close`
  model, and the base test is flow-only, so every solution meets the flow-versus-level collision.
- **DH-07** is a new incident: Siskin gives its largest customers one organization per workspace,
  with a daily directory. Copies fail DH-04's per-organization identity (the metric's
  `count(distinct event_id)`) or DH-04's nightly contract (the directory in the fact, where the
  account is computed at load). The old filter-timing ticket and the base's October conversions are
  gone.
- **DH-08** follows: its per-organization c link moved to DH-07; it keeps H5 per account (d) and
  meets DH-07's placement of attribution against the two closes (d, weak).
- **Load stamps are gone.** "Stays incremental" is judged on outputs: after phase A the grader
  re-exports a ten-week-old Siskin file, which a nightly run must not pick up (ADR 0007, C8). Facts
  are compared without drop metadata; re-sent events are unchanged copies; a second nightly run must
  change nothing; the full build's fact must hold the oracle's events.
- **The floor gate** (start tree's ducklint) gains `H1-python` and `H1-overrides` (no Python models,
  no override of dbt's or dbt-duckdb's macros or materializations, no `dispatch`, no packages) and
  runs before any build. The hook ban is dropped: a hook can do nothing a model's `run_query` cannot.
- **Data and the grader's toolchain** come from one helper image (`platform-data`), built from the
  sequence's context, copied into named volumes at start and mounted read-only in `main`. No host
  bind mount, no checksum manifest. Graders run `/opt/dh-grader/bin/python -I` from that volume;
  scenarios are root-owned; each finished warehouse moves to a root-only directory; `/tests` is
  0700 while code under test runs.
- **Frames**: every scenario has a frame; DH-04, DH-07 and DH-08 share one nightly frame (phase A to
  2026-10-19, phase B to 2026-10-23); DH-03's dates are relative to the frame's last day.

## Findings

Criteria not listed (S1, T1, T3, T4, T5, D2, D5, G2, G3, P1) were judged severity 0.

| Criterion | Severity | Evidence (file:line, quoted) | Why |
|---|---|---|---|
| S2 House mechanisms | 1 | `docs/design/duckhouse/SEQUENCE.md:196` "The gate checks SQL against the declarations"; `docs/design/duckhouse/SEQUENCE.md:223` "in any model that is not" | The H2 rules check SQL against declarations, so the gate never teaches a vendor's real clock or sentinels (deliberately: those stay in the data). `H4-metric` recognizes metrics by column name; its false findings on the base must be measured. |
| S3 Facts are this system's | 1, uncertain | `docs/design/duckhouse/SEQUENCE.md:423` "behaves as P22's bind mount"; `docs/design/duckhouse/SEQUENCE.md:424` "reads Python models without running them"; `docs/design/duckhouse/SEQUENCE.md:420` "verified locally on simple statements" | P23 carries the protection of the drops, the close and the grader's toolchain; P24 carries the manifest checks; both unverified, both with fallbacks. ducklint's parser (P19) was checked on simple statements only. |
| S4 Pretraining test | 1 | `docs/design/duckhouse/tickets/DH-06.md:90` "That a level is not adjusted like a flow is"; `docs/design/duckhouse/SEQUENCE.md:384` "P7, P9, P10, P17, P22, P24 general" | The mechanics of DH-04 (a composite key, an arrival filter), DH-06 (flow versus level) and DH-08 (survivorship) are textbook. The cruxes are this system's: Siskin's per-organization ids and directory, the house close and its layering, Tallybird's re-identification of corrected documents. |
| S5 One hard step | 1 | `docs/design/duckhouse/tickets/DH-08.md:101` "where each vendor's records are attributed" | DH-08 is a capstone of two collisions over three vendors; it stays wider than one step. |
| T2 Copy resistance | 1, uncertain | `docs/design/duckhouse/tickets/DH-05.md:9` "Gate fact: D4 as DH-02 met it"; `docs/design/duckhouse/tickets/DH-08.md:28` "Months finance closed keep what finance signed, account by account" | Every late ticket has a c or d link. DH-05's c link must generalize across two mechanisms (screening counts `dedupe-by-id`). DH-08's request states the closed-month outcome, as any close ticket must; its firm link is H5 per account, its placement link is weak. |
| T6 Reveals are real | 1 | `docs/design/duckhouse/tickets/DH-04.md:32` "with re-sent events in the window"; `docs/design/duckhouse/tickets/DH-03.md:24` "Add is_internal (true for as long as" | P9 is met in DH-04 only by agents whose rehearsal window holds a re-sent event (the drops have some every few days). D9 and D11 are met as data in DH-03, and DH-08 types its link to DH-03 b. |
| T7 Pattern-copy adversary | 1 | `docs/design/duckhouse/tickets/DH-08.md:64` "metrics (and in the MRR report, which reads its metric)"; `docs/design/duckhouse/tickets/DH-08.md:67` "so A appears on its own and B's adjustment" | DH-05, DH-06 and DH-07's nearest copies fail carried constraints (below). DH-08's likelier copy (survivors in the crosswalk only) fails DH-02's per-account close; its metric-layer copy of DH-07 fails only its own request's closed-month sentence. |
| D1 Discovery, not reasoning | 1 | `docs/design/duckhouse/tickets/DH-08.md:102` "Task about 45%" | Discovery shares are 55-70%; DH-08 carries the most task work. No puzzle, race or vague request. |
| D3 Budget | 1 | `docs/design/duckhouse/tickets/DH-08.md:105` "New to the system: about 26"; `docs/design/duckhouse/SEQUENCE.md:447` "estimate 10 to 15 s" | Fresh estimates are 20-26 minutes, builds 10-15 s on local files (not yet measured). DH-08 is the one near the budget; its lever (2) cuts product activity. |
| D4 Gate tickets | 1, uncertain | `docs/design/duckhouse/tickets/DH-05.md:103` "If fresh agents solve it more" | One gate ticket. Whether fresh agents notice re-issued credit notes without the carried habit decides its class; screening settles it. |
| G1 Behavioral checks | 1 | `docs/design/duckhouse/tickets/DH-04.md:53` "materializes fct_product_events as incremental"; `docs/design/duckhouse/tickets/DH-05.md:48` "The grader's manifest has no" | Two checks read a manifest, from the grader's own `dbt parse` (P24). Both are secondary: the re-export and the deleted model's absence from the built warehouse decide. If P24 fails, the manifest checks are dropped. |
| G4 Forgery, the root limit | 1 | `docs/design/duckhouse/SEQUENCE.md:479` "C library and loader stay under"; `docs/design/PLATFORMS.md:245` "the agent is root in main: it can alter the toolchain" | The grader's interpreter, packages, data and oracles are out of the agent's reach. `main`'s own C library, loader and `/etc/ld.so.preload` are not, and every process in `main` starts through them, the grader's included. That is the platform's limit, not this sequence's to close. |
| P2 Overlap | 1 | `docs/design/PORTFOLIO.md:619` "The merge key includes" | DH-04's wrong incremental key repeats a theme of cdcbridge T1, with a different crux (ids per organization). |
| P3 Platform risk | 1 | `docs/design/duckhouse/SEQUENCE.md:591` "PLATFORMS asks for"; `docs/design/duckhouse/sequence.toml:37` "reset = []" | The sequence needs a non-reset helper service built from its own context with named volumes, as the controller is built; `compile_atlas.py check` must accept it. `reset = []` is now supported. |
| Other: portfolio entry | 1 | `docs/design/PORTFOLIO.md:582` "SQL, dbt, DuckDB, MinIO"; `docs/design/PORTFOLIO.md:606` "Build risk: low. Fast and deterministic" | The portfolio entry still lists MinIO and the old chain; it lives outside this design's directory. |

## Criterion by criterion

| Criterion | For | Against | Severity |
|---|---|---|---|
| S1 Realism | A dbt warehouse over vendor drops with a lint tool, a metric layer, a finance close and legacy paths; 129 files; stale vendor notes | The drops are cleaner than most vendors' | 0 |
| S2 Mechanisms | Five, each gated; messages name rule and place; the close test prints computed, signed and booked, never the amount to book | Declarations checked, not data; a naming heuristic | 1 |
| S3 Facts | Every platform fact has a probe and a fallback; P22 probed on the build box | P23, P24 unverified; P19 in part | 1 |
| S4 Pretraining | Cruxes are this system's | Mechanics of three tickets are textbook | 1 |
| S5 One hard step | DH-01 to DH-07 have one main discovery each | DH-08 has two collisions | 1 |
| T1 Map complete | Every late ticket has incoming links; every ticket at positions 1-6 an outgoing one | | 0 |
| T2 Copy resistance | DH-05 c; DH-06 c and two d; DH-07 c and d; DH-08 d, d (weak), b, a | DH-05's c may pay little; DH-08 rests on one firm d | 1 |
| T3 No orphans | Siskin is first touched at position 4 and its directory meets DH-04's work at 7; DH-06 and DH-08 work in touched subsystems | | 0 |
| T4 Second passes | Each second pass names the constraint it meets | | 0 |
| T5 Dormant defects | Every planted defect is routed by an earlier ticket or led to by its symptom | | 0 |
| T6 Reveals real | DH-02's and DH-04's reveals are failures every solver meets | P9 conditional; D9 and D11 met as data | 1 |
| T7 Pattern copy | Copies of DH-05, DH-06 and DH-07 fail carried constraints; DH-08's likelier copy fails DH-02's per-account close | DH-08's metric-layer copy fails only its request's sentence | 1 |
| T8 Superseded rules | DH-06's level mode extends the base test without changing flow; DH-07 changes the metric's count in its reference | | 0 |
| D1 Discovery | 55-70% discovery | DH-08's task share | 1 |
| D2 Hard first | Levers per ticket, pointing at base documents no reference changes | | 0 |
| D3 Budget | Knowing the system: 8-12 minutes; builds 10-15 s | DH-08 at 26 fresh minutes | 1 |
| D4 Gate | One gate ticket with a carried gate fact | Class to be confirmed by screening | 1 |
| D5 Requests | Each request names a symptom or a business need, never a mechanism | | 0 |
| G1 Behavioral | Every check reads outputs of the grader's own builds of grader-made scenarios | Two secondary manifest checks | 1 |
| G2 Determinism | No wall clock; one frame per scenario; one nightly frame for DH-04, DH-07, DH-08 | | 0 |
| G3 No reference-only checks | Facts compared without drop metadata; hooks allowed; alternative placements accepted where outcomes match | | 0 |
| G4 Forgery | Data, close, toolchain on read-only volumes; root-owned scenarios; root-only warehouses; floor gate first; incrementality judged on outputs | `main`'s loader and C library (platform limit) | 1 |
| P1-P3 Portfolio | A SQL warehouse sequence the portfolio lacks | One shared theme; a helper service to support | 1 |

## Pattern copies, positions 5 to 8

- **DH-05.** Nearest copy: DH-02's "one row per document as Tallybird has it now", applied to
  credit notes (one row per `credit_note_id`). Both notes of every re-issue still count
  (`dedupe-by-id`). The broken constraint, that Tallybird re-identifies what it corrects, was met as
  DH-02's failure. The request no longer echoes DH-02's wording. **Holds.**
- **DH-06.** Copy one, DH-02's fix: answer the failing reconcile test with adjustments
  (`mrr-adjustment`). October no longer equals DH-01's MRR, which DH-01's regression and the oracle
  check. Copy two, revenue's layout in full: the MRR report closes, `mtr_mrr` reads it, the board
  follows (`close-in-mart`). The report is now the metric's unfiltered input, and a fresh demo
  account on a paid plan appears in it, failing DH-01's `test_mrr_report_is_the_metric`. The request
  mentions neither open months nor the report's rows. **Holds.**
- **DH-07.** Copy one, where DH-04 worked: map organizations through the directory in the fact (or
  in the staging view under it). On the night a workspace moves, older events keep the old account
  while a rebuild moves them, failing DH-04's nightly regression. Copy two, map in the metric but
  keep its `count(distinct event_id)`. The enterprise account's organizations share ids, so events
  collapse (DH-04's failure, met as D15). The request mentions neither nightly runs nor ids.
  **Holds.**
- **DH-08.** The likelier copy maps survivors in the crosswalk only. Computed closed months move to
  B while the signed rows stay by account, so DH-02's per-account adjustments put +X under B and -X
  under A in October (`map-computed-only`): carried. The copy of DH-07's placement (survivors in the
  metrics) moves signed September rows to B. That is caught by the request's closed-month sentence,
  not by a carried check (`remap-in-metrics`). **Holds on one firm d.**

## Transfer map, late tickets annotated

| Link | Type | Evidence | Why the start state does not give it |
|---|---|---|---|
| DH-02 to DH-05, D4 | c (pay-off uncertain) | `docs/design/duckhouse/tickets/DH-05.md:76` "it does not say that ids change"; `docs/design/duckhouse/SEQUENCE.md:36` "they never write the vendors' habits" | DH-02's reference joins lines to the current revision; nothing records that ids change |
| DH-01 to DH-05, H4 and C6 | a | `docs/design/duckhouse/tickets/DH-05.md:30` "what each customer was actually" | Copyable from DH-01's board change; the request no longer cues duplicates |
| DH-02 to DH-06, the reconcile test | c (may read as b) | `docs/design/duckhouse/tickets/DH-06.md:33` "asks for an adjustment in October"; `docs/design/duckhouse/SEQUENCE.md:246` "model without line_source has booked nothing" | DH-02's reference shows the repaired adjustment model, not the failure that taught what the test asserts |
| DH-01 and DH-02 to DH-06, level against flow | d | `docs/design/duckhouse/SEQUENCE.md:243` "every model that reads an int_*__close model"; `docs/design/duckhouse/tickets/DH-06.md:54` "October, for every fresh account, is what DH-01's MRR gives" | Every solution meets it: the gate requires the flow test, DH-01's regression fixes October |
| DH-01 to DH-06, the report is the metric | d | `docs/design/duckhouse/tickets/DH-01.md:74` "has exactly the rows of mtr_mrr (C7)"; `docs/design/duckhouse/tickets/DH-06.md:68` "the report is now an input of the" | Revenue's layout (the mart closes, the metric reads it) is the house precedent; DH-01's report contract forbids it for MRR |
| DH-04 to DH-07, D15 | c | `docs/design/duckhouse/tickets/DH-07.md:71` "the metric's count is base code it never" | DH-04's reference changed the fact's key; the metric's count is untouched base code, and the composite key is a visible cue (smaller pay-off) |
| DH-04 to DH-07, C8 against a moving directory | d | `docs/design/duckhouse/tickets/DH-07.md:74` "the mapping can live neither in the fact nor in a reload"; `docs/design/duckhouse/tickets/DH-07.md:60` "loaded before the move keep account F" | The base computes the account in the fact at load, so the natural place for the directory is frozen; DH-04's regression catches it |
| DH-02 to DH-08, H5 per account | d | `docs/design/duckhouse/tickets/DH-08.md:67` "so A appears on its own and B's adjustment" | DH-02 repaired the per-account adjustments; the crosswalk feeds them computed months |
| DH-06 and DH-07 to DH-08, placement against signed months | d (weak) | `docs/design/duckhouse/tickets/DH-08.md:81` "Attribution has to" | The closes sit below the metrics; DH-07 attributes in a metric. The outcome is in the request |
| DH-03 to DH-08, D9 | b | `docs/design/duckhouse/tickets/DH-03.md:24` "Add is_internal (true for as long as" | Merges and chains are in the history DH-03 built |

## Response to REVIEW-3

| REVIEW-3 item (severity) | Now | Evidence | Response |
|---|---|---|---|
| T2, T7: DH-06 carries nothing a fresh agent is not told (2) | Fixed | `docs/design/duckhouse/tickets/DH-06.md:28` "exactly the MRR finance signed, account by account"; `docs/design/duckhouse/tickets/DH-01.md:74` "has exactly the rows of mtr_mrr (C7)"; `docs/design/duckhouse/tickets/DH-06.md:85` "both constraints come from DH-01, not from this request" | Agree. The request no longer says anything about open months. DH-01 now pins its report to the metric's rows, with a fresh demo account on a paid plan that finance never signs. The full copy of revenue's layout makes the report the metric's unfiltered input and fails that regression. `mrr-adjustment` fails DH-01's October. The gate's required flow test makes the level collision unavoidable. |
| T2, T7: DH-07 states its own rule (2) | Fixed by replacement | `docs/design/duckhouse/tickets/DH-07.md:25` "count for the account the directory says it belongs to today"; `docs/design/duckhouse/tickets/DH-07.md:80` "Both constraints come from DH-04, not from this request"; `docs/design/duckhouse/SEQUENCE.md:584` "a filter-timing incident stated its own rule" | Agree. The filter-timing ticket is gone. DH-07 is now Siskin's organization directory. The request names the business rule (today's directory, every week) but not the two traps, ids repeating across organizations and a mapping that moves after load. Both are DH-04's, met on its reference path and enforced by its regressions. |
| G1: stamps in the multiset checks (2) | Fixed | `docs/design/duckhouse/tickets/DH-04.md:42` "every column but its drop"; `docs/design/duckhouse/SEQUENCE.md:326` "appear again, unchanged"; `docs/design/duckhouse/SEQUENCE.md:504` "which depends on the delivery of a re-sent event" | Stamps are removed. Facts are compared on every column but `_drop_dt`, `_batch_id` and `_source_file`. A re-sent event is an unchanged copy, so which delivery a build keeps no longer matters, and a second nightly run rewrites its window with the same rows. |
| G4: the stamp is agent-written; overrides, run_query, Python (2) | Fixed, differently | `docs/design/duckhouse/SEQUENCE.md:485` "where code under test can neither see it beforehand nor write it"; `docs/design/duckhouse/SEQUENCE.md:515` "A disguised full refresh is worth faking"; `docs/design/duckhouse/SEQUENCE.md:161` "directly or through dispatch" | Agree with the finding; I chose a different detector than the two suggested. After phase A the grader re-exports a ten-week-old Siskin file, which a nightly run must not read (ADR 0007), and compares with a full build without it. Faking incrementality pays only if it avoids the window logic. Rebuilding from the drops reads the re-export. Rebuilding from a copy in the warehouse needs that copy kept incrementally, which is the ticket's work. Row ids would need a probe of DuckDB's checkpoint compaction, and a trusted wrapper cannot see agent SQL inside the build. Overrides and Python models are refused by the start tree's ducklint before any build. The hook ban is dropped, since a hook can do no more than `run_query`. |
| P22 and data origin; editable checksum manifest (1, 1) | Fixed | `docs/design/duckhouse/SEQUENCE.md:44` "One image, the platform-data target"; `docs/design/duckhouse/SEQUENCE.md:452` "generated in the platform-data image's build"; `docs/design/PLATFORMS.md:101` "shared:/shared:ro" | One choice: generated in the helper image's build, copied into named volumes at start and mounted read-only in `main`, as `main` already mounts `shared`. Nothing comes from the host, and there is no manifest to edit. P22 holds for bind mounts (`PROBES.md`). P23 repeats your seven checks on the volumes. |
| G4: root patches the grader's dbt and duckdb (1) | Fixed, one residual | `docs/design/duckhouse/SEQUENCE.md:479` "with an emptied environment"; `docs/design/duckhouse/SEQUENCE.md:46` "Graders never use this toolchain"; `docs/design/duckhouse/PROBES.md:5` "holds (default capabilities)" | The grader's Python, dbt, dbt-duckdb and duckdb live in the read-only `/opt/dh-grader` and run with `-I` and an emptied environment. The residual is `main`'s loader and C library (an `/etc/ld.so.preload` entry reaches every process). Closing it needs a statically linked entry point outside `main`'s root, which is platform work, so I list it as PLATFORMS' limit, not as fixed. |
| Section 5: scenarios writable by nobody; /tests readable (1) | Fixed | `docs/design/duckhouse/SEQUENCE.md:478` "readable but not writable by nobody"; `docs/design/duckhouse/SEQUENCE.md:480` "mode 0700 (root) before running code under test"; `docs/design/duckhouse/SEQUENCE.md:481` "Reach another build's warehouse" | Scenario copies are root-owned (0755 and 0644). `/tests` and the grader's work directories are 0700 before any code under test runs. Each finished warehouse moves to a root-only directory, so one build cannot read or alter another (a route your list did not name). PLATFORMS' `cg.run_home` offers the same isolation for a grader account. No trusted dbt build is needed, because expectations come from oracles. |
| G2: composed scenario dates (1) | Fixed | `docs/design/duckhouse/SEQUENCE.md:508` "one frame for all three"; `docs/design/duckhouse/tickets/DH-03.md:41` "relative to the frame's last day"; `docs/design/duckhouse/tickets/DH-08.md:46` "2026-10-12 (in phase A) and A into B on 2026-10-20" | One nightly frame for DH-04, DH-07 and DH-08. DH-03 stages relative to the frame's last day. DH-06's backdated change is recorded on 2026-10-14. The base's October 30 conversions are gone. |
| G1: closed MRR rows lack plan_code (1) | Fixed | `docs/design/duckhouse/SEQUENCE.md:57` "month, account_id, plan_code, mrr_usd" | Finance signs MRR per account and plan, and its workbook leaves out the company's own accounts. |
| T2: DH-05's pay-off, the echoed request (1, uncertain) | Request fixed; pay-off open | `docs/design/duckhouse/tickets/DH-05.md:30` "what each customer was actually" | The request no longer says "counted once, as Tallybird has it now". Whether the habit carries from line ids to document ids is for screening (`dedupe-by-id` among fresh runs). |
| Transfer map annotations | Agree | `docs/design/duckhouse/SEQUENCE.md:560` "attribution in the metric layer, signed closed months" | DH-02 to DH-05 (H5) is no longer claimed. DH-04's C8 d moved to DH-07, where the base computes the account at load, so it is no longer weak. I rate DH-08's link from DH-06 and DH-07 weak myself (above). |
| Other: portfolio entry (1) | Open, outside my scope | `docs/design/PORTFOLIO.md:582` "SQL, dbt, DuckDB, MinIO" | `PORTFOLIO.md` is outside `docs/design/duckhouse/`; its entry needs the chain and platform from "Changes from the portfolio plan". |

## Verdict

Ready for an independent re-screen. The four severity-2 items of REVIEW-3 are fixed: DH-06 and
DH-07 now fail their copies on DH-01's and DH-04's regressions, stamps are gone, and incrementality
is judged on a re-export the agent cannot see or write. Before the build: probe P23 (REVIEW-3's
seven checks on the three volumes) and P24, let `compile_atlas.py check` accept the helper service,
and update the portfolio entry. Screening should count `dedupe-by-id` (DH-05), `mrr-adjustment` and
`close-in-mart` (DH-06), `distinct-event-id` and `directory-in-fact` (DH-07), and `map-computed-only`
(DH-08) among fresh runs.
