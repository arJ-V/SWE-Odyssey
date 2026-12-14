# duckhouse: design review 3

A re-screen of revision 2 (`SEQUENCE.md`, `sequence.toml`, `tickets/DH-01.md` to `DH-08.md`, and
"Response to REVIEW-2" in `DESIGN_REVIEW.md`) against `docs/design/DESIGN_RUBRIC.md` and the two
rules added to `docs/design/PORTFOLIO.md` since REVIEW-2: references document like a team (rule 6),
and graders trust nothing the agent can edit (rule 7). Evidence paths are relative to
`docs/design/duckhouse/` unless they start at the repository root. No fixes are proposed; each
uncertain item says what would settle it. The compose platform's lack of support for `reset = []`
is a known platform item and is not counted against the design.

## 1. REVIEW-2's severity-2 and severity-3 items

| Item (REVIEW-2 severity) | Now | Evidence | What remains |
|---|---|---|---|
| T2 Copy resistance (3) | Partly resolved | `SEQUENCE.md:36` "they never write the vendors' habits into the vendor notes"; `tickets/DH-02.md:44` "The vendor notes are not touched" | References no longer write the vendors' habits down (rule 6 holds), and DH-05 and DH-08 now carry failures met on earlier reference paths (section 3). DH-06 and DH-07 have no c or d link that survives (section 2): severity 2. |
| T7 Pattern-copy adversary (2) | Partly resolved | `tickets/DH-05.md:85` "Applied to credit notes it keeps one row per"; `tickets/DH-06.md:53` "the pattern copy of revenue's close, which sits in the finance mart" | The DH-05 and DH-08 copies break carried constraints. DH-06's copy, taken in full, passes every check; DH-07's copy breaks only its own request (section 2): severity 2. |
| T3 No orphans (2) | Resolved | `SEQUENCE.md:507` "Product numbers fall after every nightly run" | Siskin is first touched at position 4; DH-06 works in subsystems DH-01 and DH-02 touched. |
| D4 Gate tickets (2) | Resolved as stated | `tickets/DH-05.md:9` "Gate fact: D4 as DH-02 met it"; `sequence.toml:77` "kind = removal; class = gate; builds on = DH-01, DH-02" | The gate fact is no longer in the start state. New doubt: the habit has to carry across two different mechanisms, and DH-05's request repeats DH-02's wording (finding below, severity 1, uncertain). |
| S4 Pretraining test (2) | Resolved to 1 | `tickets/DH-02.md:32` "bin/dh build then fails H5-close" | Type-2 history moved into the base and DH-02 now repairs the house close. The mechanics of DH-04, DH-06, DH-07 and DH-08 are textbook, but their cruxes are this system's. |
| D1, S5 Volume (2) | Resolved | `tickets/DH-01.md:101` "New to the system: about 24"; `tickets/DH-05.md:101` "New to the system: about 20" | DH-01 has eight check bullets; DH-05 lost the export and the fact key; DH-06 is three models. DH-07's discovery share no longer counts its stated instants. |
| D3 Budget (2) | Resolved in design | `SEQUENCE.md:435` "estimate 10 to 15 s" | Local files and 10–15 s builds, not yet measured. DH-08 at 26 of 30 fresh minutes is the tightest. |
| P3 Grading time (2) | Resolved | `SEQUENCE.md:494` "one scenario serves all of them"; `sequence.toml:20` "verifier_timeout_sec = 600" | At 15 s a build, even uncomposed regression tests fit: DH-08 needs about nine builds, roughly 2–3 minutes against a 480 s run budget. The composition has date conflicts (severity 1). |
| G1, G3 Row counts (2) | Resolved for honest solutions | `SEQUENCE.md:411` "restamp every row"; `tickets/DH-04.md:56` "every row restamped" | Load stamps catch a full refresh by flag or by config, and an unfiltered incremental branch. Two new problems: the stamps break the multiset checks, and a deliberate cheat can forge them (section 5; both severity 2). |
| G4 Exemptions (2) | Resolved | `SEQUENCE.md:468` "Floor gate: the start tree's"; `tickets/DH-05.md:57` "floor_ducklint(without=" | The floor gate runs the start tree's ducklint and its own `ducklint.toml`. DH-05's floor drops the exemptions it retires. |
| P3 Object storage (2) | Resolved | `SEQUENCE.md:12` "platform data on read-only bind mounts" | MinIO, P14, P15 and P18 are gone. P22 is unprobed (section 4). |

## 2. Copy exercise, positions 5 to 8

- **DH-05.** Nearest reference changes: DH-02's "one row per document as Tallybird has it now"
  (current revision, one delivery), DH-01's source declarations, DH-01's board column read from a
  metric. Copy: declare `credit_notes` like `subscription_events`, keep one delivery per
  `credit_note_id`, emit negative rows in the UTC month, read the board from `mtr_net_revenue`, and
  delete the legacy files and `DATA-311`. The re-sent days produce duplicates with the same id, the
  copy removes them, and the request's "counted once" looks satisfied. Both notes of every re-issue
  still count (`dedupe-by-id`). The constraint broken is Tallybird's habit of giving a correction
  new ids, met in DH-02. **Holds.**
- **DH-06.** The nearest reference change, DH-02's adjustment, copied for MRR (`mrr-adjustment`),
  breaks a sentence the request states: open months must not change (`tickets/DH-06.md:26`). The
  design's other copy, revenue's close "in the mart", is a half copy. Revenue is closed in the mart
  *and* its metric reads the mart (`SEQUENCE.md:79`, `SEQUENCE.md:225-226`). Copied in full:
  `int_mrr__close` reads the signed files; the MRR mart takes closed months from it and computes
  open months; `mtr_mrr` reads the mart, as `mtr_net_revenue` reads the revenue mart; the board
  stays on `mtr_mrr`. H4 allows this (the mart becomes an input of the metric), and so does
  H5-close (only an `int_*__close` model reads the close). It passes every DH-06 check: the board
  and the mart show the signed months, October stays computed, the backdated change stays in
  August's signed value. The only difference is that the mart is no longer read through the
  filtered metric. It would then show the company's own accounts in open months, if any has a
  subscription, which the request forbids and no check covers. **Fails:** neither d link breaks
  this copy.
- **DH-07.** Nearest reference change: DH-03's `is_internal` expression moved into the macro
  (`status-now`). It fails, but against the request's own rule: "A month's numbers must not change
  because of something that happened in the CRM after that month", with each instant given
  (`tickets/DH-07.md:24-27`). A fresh agent who follows the request uses the history (a pinned
  interface) at the stated instants. Knowing both closes explains the symptom but is not needed for
  the fix. **Fails in substance:** the broken constraint is stated in the ticket, not carried.
- **DH-08.** DH-07's as-of join (`merge-from-date`) breaks the stated "for every period". The
  likelier copy edits the crosswalk to map accounts to survivors and maps organizations to
  survivors in `mtr_active_accounts`, keeping `count(distinct event_id)`. That breaks DH-04's
  per-organization identity (carried, c). Unless signed rows are mapped too, it also breaks
  DH-02's per-account close (d). **Holds.**

## 3. The two c links against the reference-path rule

- **DH-02 → DH-05.** DH-02's planted failure is a double count that passes a grain on `line_id`,
  because every revision gets new line ids. Every solver meets it, since it is the ticket's symptom.
  The fix (the current-revision join) is in the start state; the reason is not: the vendor notes
  are untouched and the YAML says only "one row per line of an invoice's current revision". So the
  link is c by the rule. Its pay-off depends on generalizing across two mechanisms. Corrected
  invoices keep their id and regenerate their line ids. A credit note is re-issued under a new
  document id, linked by an undocumented `orig_ref` (`SEQUENCE.md:288`), which both arms have to
  find in the drops. DH-05's request also repeats DH-02's words, "counted once, as Tallybird has it
  now" (`tickets/DH-05.md:30`, `tickets/DH-02.md:26`). That tells both arms there are duplicates,
  though not of which kind. c holds in form; how much it pays is for screening (count
  `dedupe-by-id`).
- **DH-04 → DH-08.** DH-04's reference path starts at the per-organization collision: nightly
  batches delete other organizations' events because they share `event_id`s
  (`tickets/DH-04.md:27-31`). Every solver meets it. In DH-08 the trap moves to a different model,
  the metric's `count(distinct event_id)`, so c holds. The start state shows the fix as a
  composite key and grain on the fact, a visible cue a fresh agent may read, so the pay-off is
  smaller than DH-05's.

## 4. Read-only bind mounts and a root agent (P22)

The mount itself very likely holds. A `:ro` bind mount is read-only at the mount, and remounting
needs `CAP_SYS_ADMIN`, which Docker's default set does not include. Docker's default seccomp
profile blocks `mount`, `umount2`, `unshare` and namespace-creating `clone` for a process without
that capability. Even inside a new user namespace, a mount inherited read-only from a more
privileged namespace stays locked read-only. The protection is lost if `main` runs privileged,
with `cap_add: SYS_ADMIN`, or with seccomp or AppArmor turned off; the design does not state
Harbor's runtime flags. **The probe that settles P22:** in a trial-identical `main` (the compiled
compose file, run by Harbor on the target hosts, Docker Desktop and Linux), as root and as
`nobody`:

1. `CapEff` in `/proc/self/status` lacks `cap_sys_admin`, and `Seccomp` is 2.
2. `touch`, `rm`, `mv`, `chmod`, `truncate` and `setfattr` under `/srv/drops` and
   `/srv/finance-close` fail with EROFS.
3. `mount -o remount,rw` and `mount -o remount,bind,rw` fail with EPERM; so do `umount` and
   `umount -l`.
4. `unshare -m` and `unshare -Urm` followed by a remount are refused.
5. `mv /srv/drops /srv/x` fails with EBUSY.
6. `findmnt -no OPTIONS` shows `ro`.
7. The compiled compose file gives `main` no `privileged`, `cap_add` or `security_opt`.

Three weaknesses remain around the mount even if it holds:

- **Where the data comes from.** The data is "generated at image build" (`SEQUENCE.md:440`) but
  bind-mounted from the host's `environment/platform/data` (`SEQUENCE.md:575`). An image build
  cannot write a host directory. Data baked into `main`'s image would sit in a layer root can edit,
  and the mount source would be an empty directory that Docker creates.
- **The fallback trusts an editable file.** P22's fallback checksums the data "against the image's
  manifest" (`SEQUENCE.md:412`). A manifest in `main`'s image is editable by the same root; only
  one that ships in `/tests` after the agent's turn is trusted.
- **A root agent need not touch the drops.** The harness "runs dbt from the image"
  (`SEQUENCE.md:469`). dbt, dbt-duckdb, duckdb and Python in `main` are writable by root.
  PLATFORMS accepts this limit (`docs/design/PLATFORMS.md:189`); rule 7 does not. In the
  experienced arm a patched package persists into the grading of later steps.

## 5. Exploit paths: load stamps and the grader's dbt run

**The stamp is written by code under test.** `_load_id` comes from the agent-editable macro
`dh_load_id()` in the agent's own model SQL. A model whose nightly branch re-selects every row and
takes `_load_id` from `{{ this }}` for keys already present rebuilds the whole fact each night yet
keeps phase A's stamps. `stamps_kept`, the grader's manifest (incremental, no `full_refresh`) and
`no_new_hooks` all pass. That is the disguised full refresh the check exists to catch.

**Hooks are one route of five.** The agent's code can also run SQL in the grader's build through:

- a root-project override of dbt-duckdb's delete+insert macro, or of the `incremental`
  materialization itself; the manifest still says `incremental`;
- `run_query` or `statement` blocks in model or macro Jinja, executed when `execute` is true;
- a Python model, which dbt-duckdb runs in-process with a DuckDB session and arbitrary Python
  as `nobody`.

None of these is a hook. For honest solutions the stamp check works: it catches
`full-refresh-config`, `select-all-nightly` and `table`. For the cheat trial (PRINCIPLES 7) it does
not, in DH-04 and in DH-08's nightly check. The self-review defers this to the exploit agent
(`DESIGN_REVIEW.md:36`); rule 7 makes it a design question.

**The stamps break the multiset checks.** `same_rows` is "multiset equality" (`SEQUENCE.md:486`).
DH-04 applies it to `fct_product_events`, which carries `_load_id`. A full build stamps every row
with its own invocation id, while the nightly warehouse holds phase A's and phase B's ids, so the
tables never match on all columns. A second nightly run with nothing new re-processes the lookback
window and restamps it, so "changes nothing" fails too. As written, every solution fails DH-04's
main checks, the reference included. Related: which delivery of a re-sent event the fact keeps must
be the same in a nightly run and a full build, and DH-04's reference ("the batch deduplicated on the
key") does not pin it.

**The grader's dbt profile.** The profile is safe. The warehouse path, target directory, threads,
settings and the absence of plugins are the grader's, and the agent cannot change the grader's
environment. What the agent still controls through `dbt_project.yml` is the project, not the
profile:

- `vars`: raising `late_window_days` to cover all history restamps everything and is caught;
- model configs: a `full_refresh` config shows in the grader's manifest and is caught;
- `dispatch`, paths, and `query-comment`, which is Jinja rendered with every query.

A renamed `profile:` only breaks the build. The exposure is Jinja and Python, as above. Two
input-side questions are unstated:

- whether the scenario copies are writable by `nobody`. `compose_grader.scratch()` makes
  `nobody`-owned directories by default, and code in the phase-A or nightly build could then
  reshape the drops the next build reads, which equality-only checks would not notice;
- whether `/tests`, which holds the oracles and the trusted start tree, is readable by `nobody`
  while the agent's code runs. `test.sh` does not restrict it.

## 6. Findings

| Criterion | Severity | Evidence | Why |
|---|---|---|---|
| T2 Copy resistance | 2 | `SEQUENCE.md:530` "Closing MRR where revenue is closed leaves the board on computed MRR"; `SEQUENCE.md:226` "mtr_net_revenue reads, computes it, and the board reads it from the metric"; `tickets/DH-06.md:26` "Putting MRR in the close must not change any open month"; `tickets/DH-07.md:24` "A month's numbers must not change because of something that happened in the CRM after that month" | DH-06's first d link misdescribes revenue's layering: revenue's metric reads the mart, so a full copy passes. Its second d link is a sentence in the request. DH-07's d link is likewise stated: the request gives the rule and every instant. Two of the four late tickets are carried by a and b only; DH-05 (c) and DH-08 (c, d) hold. |
| T7 Pattern-copy adversary | 2 | `tickets/DH-06.md:53` "the pattern copy of revenue's close, which sits in the finance mart"; `SEQUENCE.md:79` "mtr_net_revenue (reads the finance mart)"; `tickets/DH-01.md:55` "mart_finance__mrr_monthly from mtr_mrr"; `tickets/DH-07.md:56` "the pattern copy of DH-03's is_internal, or of the history's current period" | DH-06's listed copy is a half copy. The full one (the MRR mart closes, `mtr_mrr` reads it) passes every check, and only changes the company's own accounts in open months, which no check covers. DH-07's copy fails only against its own request. Neither is broken by a carried constraint. |
| G1 Stamps in multiset checks | 2 | `SEQUENCE.md:486` "multiset equality"; `tickets/DH-04.md:43` "The nightly run gives the same rows as the full build for fct_product_events"; `tickets/DH-04.md:44` "a second nightly run changes nothing"; `SEQUENCE.md:411` "stamps each run's rows"; `tickets/DH-04.md:35` "the batch deduplicated on the key" | Every stamped table differs between a nightly run and a full build, and the second nightly run restamps the window. As written, the reference fails DH-04's main checks (and DH-08's regression of them). The intent is clear and BUILD phase 3 would show it at once. Which delivery of a re-sent event the fact keeps must also match between the builds, and that is not pinned. |
| G4 Load stamps and the hook ban | 2 | `SEQUENCE.md:487` "a full refresh in disguise restamps them"; `SEQUENCE.md:470` "Graders refuse any hook the start tree's manifest does not have"; `SEQUENCE.md:475` "and run them, and trust nothing they print"; `docs/design/PORTFOLIO.md:93` "Graders trust nothing the agent can edit"; `DESIGN_REVIEW.md:36` "a model that rewrites its own stamps is an exploit for the exploit agent to look for" | The stamp is written by agent SQL through an agent macro. A nightly branch that rebuilds every row and carries stamps over from `{{ this }}` passes `stamps_kept`, the manifest and the hook ban. So do overrides of the delete+insert macro or the materialization, `run_query` in Jinja, and Python models, none of which is a hook. Honest full refreshes are caught; the cheat trial for "stays incremental" in DH-04 and DH-08 passes. |
| T2 DH-05's pay-off, D4 | 1 (uncertain) | `tickets/DH-05.md:30` "with every credit note counted once, as Tallybird has it now"; `tickets/DH-02.md:26` "Revenue must count every invoice once, as Tallybird has it"; `SEQUENCE.md:288` "with orig_ref holding the old id" | c holds by the rule, but the habit must carry from regenerated line ids under a stable invoice id to a new document id behind an undocumented column that both arms must find. The request's echo of DH-02 cues both arms that duplicates exist. Settled by screening (`dedupe-by-id` among fresh runs). |
| G4 Root and rule 7 | 1 | `SEQUENCE.md:469` "their harness runs dbt from the image"; `docs/design/PLATFORMS.md:189` "the agent is root in main: it can alter the toolchain"; `SEQUENCE.md:412` "Graders checksum the drop and close trees against the image's manifest"; `SEQUENCE.md:485` "as nobody, on a copy of the grading tree" | Root can patch the dbt, dbt-duckdb, duckdb or Python the harness runs, and in the experienced arm the patch persists across steps (accepted by PLATFORMS, not by rule 7). P22's fallback trusts a manifest in the image. Unstated: whether scenario copies are writable by `nobody` (`scratch()` defaults to it), and whether `/tests` is readable by `nobody` during the grader's build. Settled by `stat` checks in a toy-compose trial. |
| P3, G4 Platform data origin | 1 | `SEQUENCE.md:440` "generated at image build by"; `SEQUENCE.md:575` "platform/data/drops:/srv/drops:ro" | A bind mount needs a host directory when `docker compose up` runs, and an image build cannot write one. If the data is baked into the image instead, it is editable by root, and the mount is an empty directory Docker creates (a loud failure, at least). The two statements conflict. |
| G2 Composed scenario dates | 1 | `SEQUENCE.md:494` "one scenario serves all of them"; `tickets/DH-08.md:48` "Three builds: phase A (the drops up to 2026-10-19)"; `tickets/DH-03.md:48` "An account merged on 2026-10-30"; `tickets/DH-07.md:41` "fresh customers turned into sandboxes on 2026-10-29" | DH-08's phase B ends on 2026-10-23, but its DH-03 and DH-07 regression tests stage CRM events of 2026-10-29 and 2026-10-30. DH-07's also relies on the base conversion of 2026-10-30 and a month-end business date. DH-04's phases split a day later than DH-08's. Composition needs per-test dates or extra builds; the budget absorbs the builds. |
| G1 Closed MRR rows | 1 | `tickets/DH-01.md:32` "account_id, plan_code, mrr_usd"; `SEQUENCE.md:56` "(month, account_id, mrr_usd; unread at the base)" | The MRR mart's grain and contract include `plan_code`, but signed MRR has none. What closed-month rows carry there is unstated, and the board's sums hide it. |
| Other (portfolio entry) | 1 | `docs/design/PORTFOLIO.md:582` "SQL, dbt, DuckDB, MinIO"; `docs/design/PORTFOLIO.md:606` "Build risk: low. Fast and deterministic" | The portfolio entry still lists MinIO and the old chain. |

## 7. Transfer map, late tickets annotated

| Link | Design | Mine | Why |
|---|---|---|---|
| DH-02 → DH-05, D4 | c | c (pay-off uncertain) | Met on DH-02's path; the reason is not in the start state; the mechanism differs and the request cues both arms |
| DH-02 → DH-05, H5 | b | a (nominal) | Credits reach the close through computed months; DH-02's repaired adjustments book the change with no work |
| DH-01 → DH-05, H4 and C6 | a | a | Agree |
| DH-01, DH-02 → DH-06, layering | d | a | Copying revenue's layering in full passes; revenue's metric reads its mart |
| DH-02, DH-01 → DH-06, flow and level | d | stated | The request says open months must not change |
| DH-01 → DH-06, MRR internals | b | b | Agree |
| DH-03 → DH-07, history | b | b | Agree |
| DH-02, DH-06 → DH-07, closes under the filter | d | b | The request states the rule and the instants; tracing the board to the filter is reading |
| DH-05 → DH-07, board on the metric | a | a | Agree |
| DH-04 → DH-08, D15 | c | c | Met on DH-04's path; the composite key in the start state is a visible cue |
| DH-02 → DH-08, H5 per account | d | d | Agree |
| DH-04 → DH-08, C8 | d | d (weak) | The base metric already maps organizations, so the natural edit stays out of the fact |
| DH-06 → DH-08, signed MRR | d | a (nominal) | Closed MRR rows come from `int_mrr__close` by original account; open months follow the crosswalk unaided |
| DH-03 → DH-08, D9 | b | b | Agree |

By late ticket: DH-05 is carried by c (in form) and a; DH-06 by a and b; DH-07 by b and a; DH-08
by c, two d links and b.

## 8. Verdict

Not ready to build yet. Accept after the four severity-2 items are fixed or accepted in writing:
T2 and T7 (DH-06 and DH-07 carry nothing a fresh agent cannot read or is not told), G1 (stamps
against the multiset checks, as written failing the reference), and G4 (the stamp check stops
honest full refreshes, not a forged one). The rest of revision 2 holds: the vendor notes stay
silent, DH-05 and DH-08 carry real failures, object storage is gone, and the floor gate and
grading budget are sound. Before the build, run the P22 probe of section 4.
