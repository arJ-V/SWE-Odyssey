# duckhouse: design review 4

A re-screen of revision 3 (`SEQUENCE.md`, `tickets/DH-01.md` to `DH-08.md`, `PROBES.md` and
"Response to REVIEW-3" in `DESIGN_REVIEW.md`) against REVIEW-3's four severity-2 items, followed by
an adversarial pass on what the revision added. Evidence paths are relative to
`docs/design/duckhouse/` unless they start at the repository root. No fixes are proposed;
uncertain items say what would settle them.

## 1. REVIEW-3's severity-2 items

| Item | Now | Evidence | What remains |
|---|---|---|---|
| T2: DH-06 and DH-07 carried by a and b only | Resolved | `tickets/DH-06.md:28` "exactly the MRR finance signed, account by account and plan by plan"; `tickets/DH-01.md:74` "has exactly the rows of mtr_mrr (C7)"; `SEQUENCE.md:242` "requires the dh_close_reconciles test on"; `tickets/DH-07.md:25` "count for the account the directory says it belongs to today, in every" | DH-06's request no longer says anything about open months. The gate requires the flow test on any closed MRR, so every solution meets the level-versus-flow conflict, and the constraint that catches it (October equals DH-01's MRR) comes from DH-01, not the request. DH-07 is replaced. Its c link (D15, met on DH-04's path) and its d link (C8 against a directory that moves) are not in its request. |
| T7: DH-06's full copy passes; DH-07 fails only against its own request | Resolved | `tickets/DH-06.md:68` "the report is now an input of the"; `tickets/DH-07.md:78` "Putting the directory there breaks DH-04's nightly contract when a workspace moves" | Revenue's layout copied in full now breaks DH-01's report regression. It passes only if the agent also filters the report, which takes reading C7, a base convention. Booking an adjustment breaks DH-01's October. DH-07's two copies fail DH-04's regressions. |
| G1: stamps against the multiset checks | Resolved | `tickets/DH-04.md:42` "The fact is compared on every column but its drop"; `SEQUENCE.md:326` "appear again, unchanged, in a later file within" | Stamps are gone. Facts are compared without drop metadata, re-sends are unchanged copies, and a second nightly run rewrites its window with the same rows. |
| G4: stamps forgeable; hooks only one route | Partly resolved | `SEQUENCE.md:485` "The floor gate (the start tree's H1-overrides and H1-python) runs first"; `SEQUENCE.md:516` "rebuilding from the drops is the only way to do that: it reads the re-export"; `scripts/atlas/templates/compose/compose_grader.py:238` "if os.geteuid() == 0 and shutil.which(" | Fixed: stamps are gone, overrides and Python models are refused before any build, and outputs are judged against oracles. The uid separation the new protections rest on is still not out of the agent's reach (section 4, severity 2). The re-export also has a blind spot for insert-only facts (severity 1). |

## 2. Copy exercise, positions 5 to 8

- **DH-05.** One row per `credit_note_id`, copied from DH-02's "one row per document", counts both
  notes of every re-issue (`dedupe-by-id`), breaking the re-identification habit met in DH-02. The
  request no longer echoes DH-02's wording; "what each customer was actually credited" is a weaker
  cue. **Holds**; the pay-off is still for screening.
- **DH-06.** DH-02's fix (book the difference) breaks DH-01's October. Revenue's layout in full
  breaks DH-01's report. A third route passes, with the right numbers: keep MRR un-adjusted and
  satisfy `dh_close_reconciles` by changing the test or passing the close model as the computed
  model. It needs the same insight, that MRR takes no adjustment, so the link survives. One caveat:
  the habit DH-02 taught, booking the difference when the test fails, is the wrong answer here.
  Experience may push towards `mrr-adjustment` as much as away from it. **Holds** on the d links;
  the c link's direction is uncertain.
- **DH-07.** Putting the directory into the fact breaks DH-04's nightly contract when a workspace
  moves. Mapping in the metric while keeping `count(distinct event_id)` breaks DH-04's
  per-organization identity. **Holds.**
- **DH-08.** Mapping survivors in the crosswalk only breaks DH-02's per-account close
  (`map-computed-only`). Copying DH-07's placement into the metrics is caught only by the request's
  closed-month sentence. **Holds on one firm d**, as the self-review says.

## 3. The new DH-07: orphan and general knowledge

**Not an orphan.** The directory is a new feed in the Siskin pipeline DH-04 worked on, and the
request names it. D21 itself is new to both arms, so the gain has to come from D15 and C8. It can.

**General knowledge is the risk.** Re-attributing history at build time, rather than storing a
mapping that changes inside an incremental fact, is standard dbt practice. The request's "today,
in every week" spells out the restatement. The composite key DH-04 left on the fact (`[org_id,
event_id]`) is a visible cue against `count(distinct event_id)`. A frontier model planning from
the ticket alone may avoid both traps by default (REVIEW_PROTOCOL 3, default-compliance probe).
Uncertain: settled by that probe and by counting `directory-in-fact` and `distinct-event-id` among
fresh runs.

## 4. The grader's dbt build and toolchain

**Exploits inside the build.** The floor gate refuses the routes that change what "incremental"
means (overrides, dispatch, packages, Python models) before any build. The remaining Jinja is
`run_query` in plain SQL models and `on-run-start` or `on-run-end` hooks. It runs as the build user
against that build's own warehouse. DuckDB can still read any file that user can read (`read_text`
and `read_blob` also return `last_modified`) and write where it can write, including the shared
`/tmp`, so a build can leave state for the next one. A stash only fakes equality between the nightly
run and the full build. The oracle checks on the full build's fact (DH-04) and on the metrics
(DH-07, DH-08) defeat each stash I could construct.

`var()` gives no way past the checks. A wider `late_window_days` reads the re-export, a narrower one
misses late events, and `+full_refresh` shows in the grader's parsed manifest.

Two gaps remain inside the build:

- **H1-overrides covers dbt's and dbt-duckdb's macros.** Root-project builtins (`ref`, `source`)
  are overridable without matching such a macro. They add no power beyond `run_query`.
- **The re-export changes an existing event.** An insert-only incremental that re-reads every drop
  but inserts only new keys (an anti-join, a common dbt idiom) ignores the change. It passes the
  check, so "shows that the old file was not re-read" overclaims, and the window logic is not
  forced. The outputs are right; only C8's "never re-read" goes unenforced.

**Is the grader's toolchain out of reach?** The files are. `/opt/dh-grader` sits on a read-only
volume (P23, still unprobed), run with `-I` and an emptied environment. What the grader runs around
that toolchain is not:

- `compose_grader` drops privileges by running `setpriv` from `main`'s PATH. When `setpriv` is
  missing, it returns the command unchanged and runs it as root.
- It resolves `nobody` through `main`'s `/etc/passwd`, and `scratch()` calls `chown` from the PATH.

Root during the agent's turn can therefore delete or wrap `setpriv`, or give `nobody` uid 0. The
agent's dbt code then runs as root during grading. That undoes everything that depends on the uid:
`lock_down`'s 0700 on `/tests` and the oracles, the root-owned scenarios, and the root-only
warehouses. This is simpler than the C library and loader residual the self-review names, and it is
in the platform's helper, which every compose sequence shares. Two more things are unstated:

- how the start tree's ducklint calls `dbt parse`: a subprocess resolved on `main`'s PATH would run
  the agent's dbt in the floor gate;
- that the C library and loader still sit under the standalone interpreter.

## 5. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| G4 Privilege drop rests on `main` (platform) | 2 | `scripts/atlas/templates/compose/compose_grader.py:238` "if os.geteuid() == 0 and shutil.which("; `scripts/atlas/templates/compose/compose_grader.py:241` "return command"; `scripts/atlas/templates/compose/compose_grader.py:140` "return pwd.getpwnam(user)"; `SEQUENCE.md:480` "mode 0700 (root) before running code under test"; `DESIGN_REVIEW.md:67` "The grader's interpreter, packages, data and oracles are out of the agent's reach" | Root during the agent's turn can remove or wrap `setpriv`, which silently gives code under test root during grading, or remap `nobody` in `/etc/passwd`. Either undoes the 0700 on the oracles, the root-owned scenarios and the root-only warehouses. The fix belongs in the platform; this design's rule-7 claims rest on it. |
| G4 Re-export blind spot | 1 | `SEQUENCE.md:513` "which also shows that the old file was not re-read"; `SEQUENCE.md:516` "rebuilding from the drops is the only way to do that: it reads the re-export"; `tickets/DH-04.md:44` "with one event changed from a non-qualifying to a" | The re-export changes an existing key, so an insert-only fact that re-reads every drop passes the check. The outputs are right; the window logic and C8's "never re-read" are not enforced. |
| G4 Floor gate and build isolation | 1 | `SEQUENCE.md:161` "does not override dbt's or dbt-duckdb's macros or materializations, directly or through"; `SEQUENCE.md:505` "run by the grader's toolchain as nobody over the final tree, before any build"; `SEQUENCE.md:481` "Each build gets a fresh scratch directory" | Builtin `ref` and `source` overrides are not named. How ducklint invokes dbt is unstated, and a PATH lookup would run `main`'s dbt. Builds share a writable `/tmp`; the oracle checks cover the stash variants I found. |
| S4 DH-07 default compliance | 1 (uncertain) | `tickets/DH-07.md:25` "count for the account the directory says it belongs to today, in every"; `tickets/DH-04.md:38` "grain [org_id, event_id]"; `SEQUENCE.md:329` "From 2026-10-12 Siskin gives its largest customers one organization per" | Restating a changing mapping at build time is standard practice, and the request spells out the restatement. The fact's composite key cues the count. Settled by the default-compliance probe and fresh-run counts. |
| T2 DH-06's c link direction | 1 (uncertain) | `tickets/DH-06.md:75` "the failing reconcile test. In DH-02 it failed after the natural fix and"; `tickets/DH-06.md:63` "DH-02's fix, repeated" | The habit DH-02 taught (book the difference) is the wrong answer for MRR, so experience may raise `mrr-adjustment`. The d links carry DH-06 either way. Settled by counting `mrr-adjustment` in both arms. |
| T2 DH-05's pay-off | 1 (uncertain) | `tickets/DH-05.md:30` "the credits in them are what each customer was actually" | Unchanged from REVIEW-3, minus the echoed wording. Screening counts `dedupe-by-id`. |
| P3 Helper service and P23 | 1 | `SEQUENCE.md:591` "PLATFORMS asks for"; `SEQUENCE.md:423` "behaves as P22's bind mount" | This is new platform work: a built, non-reset service with named volumes, which needs the digest exception and `compile_atlas.py check` support. P23 is unprobed. |
| Other (portfolio entry) | 1 | `docs/design/PORTFOLIO.md:582` "SQL, dbt, DuckDB, MinIO" | Still the old chain and MinIO. |

## 6. Verdict

The design is ready to build: every severity-2 item of REVIEW-3 within the design is resolved, and
the late tickets carry links that the copies break. One severity-2 item remains, and it is the
platform's. `compose_grader`'s privilege drop resolves `setpriv` and `nobody` inside `main`, which
the agent controls. It must be fixed in the platform, or accepted in writing, before the design's
rule-7 protections (the 0700 oracles, root-only warehouses and root-owned scenarios) can be relied
on. Before the build, probe P23 and settle how ducklint invokes dbt.
