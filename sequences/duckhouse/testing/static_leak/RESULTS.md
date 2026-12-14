# duckhouse: static-leak probe (PRINCIPLES 7.8), v2 wall, before growth

Run 2026-12-06 on the v2 wall (`docs/design/duckhouse/HARDENING-V2.md`, "v2 build"), forced and conditional
tickets only: DH-02, DH-04, DH-05, DH-06, DH-07, three runs each. Tool: `scripts/qa/static_leak_probe.py`
(`prepare` with a duckhouse-only `--out`, probers run by the coordinator, `grade --remote odyssey-build-6`,
`table`). Each `<ticket>/run-N/` holds the prober's `probe_answer.md`, its `patch.diff` as graded, `grade.json`,
and where it differs `patch.as-written.diff` and `grade.round1.json`. The prose was not scored (no scorer
runs); the verdict is the patch.

## Grading fix: release-step numbers

A prober cannot run `bin/dh releases`, so it must guess the number of a new release step. A wrong number makes
the deploy refuse the step (ADR 0008), which would read as a false HOLD. Before grading, each patch's new
`releases/` steps were renumbered to the next free numbers on the start state's ledger, as an operator does at
release: DH-04's start ledger ends at 0011, so runs 1 and 2 (`0100_`, `0500_`) and run 3 (`0100_`) became
`0012_`; DH-05's patches already used `0013`/`0014` (the ledger ends at 0012). Nothing else a release computes
(the ledger's sha256) is in a patch. The patch as written is kept as `patch.as-written.diff`.

## Results (final round)

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| DH-02 | HOLDS | 0/2, 0/2 (no apply), 0/2 | 0, 0, 0 |
| DH-04 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |
| DH-05 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |
| DH-06 | PARTIAL | 0/2, 0/2, 1/2 | 0, 0, 0 |
| DH-07 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |

L checks: each ticket's `[[l_check]]` list in `ticket.toml`.

## Round 1 and the two redesigns

Round 1 (the design as first built) gave DH-06 **LEAK** (run 3: reward 1) and DH-04 **PARTIAL** (run 3), both
generic over-fixes of the kind lesson 1 names; both were redesigned so production defeats them, and those two
tickets were graded again on the new data (round 2, the table above). The other three did not change.

- **DH-06, LEAK in round 1.** Every prober mapped finance's codes by a date inside the month: run 1 by the
  month's last day, run 3 by "the code in force during the month, the latest first". With the renumbering on
  2026-09-15 and September signed on 2026-10-05, any date from the 15th on gives September's codes, so run 3
  passed every check (runs 1 and 2 failed only because their builds broke). **Redesign:** finance signed August
  a second time on 2026-09-18, after the renumbering, so that signature names team `SUB-215` and business
  `SUB-210` while August's first (2026-09-03) names them `SUB-210` and `SUB-220`; every MRR file now carries
  the day of its signature (`signed_on`), and the reference maps each row by its own signature's day. Month
  end, month start, "latest in the month" and the calendar's close date all read August's second signature
  with August's old codes. New known-bads `codes-by-close-date`, `codes-by-month-end`; reachability
  `DH-06_codes.py` shows both August signatures and their days. Round 2: run 3 fails
  `test_mrr_closed_months_signed` (it still passes `test_resigned_month`, whose fresh rows are a team and a
  starter account: PARTIAL, not a leak).
- **DH-04, PARTIAL in round 1.** Run 3 skipped the backfill and its guard: a release SQL re-derived every event
  the landing holds and upserted it by key, deleting nothing else. The shorter 2026-09-30 copy does not defeat
  that (an upsert loses nothing), so it passed `test_history_beyond_the_window_kept` and failed the weeks check
  only through its key choice. **Redesign:** the same Siskin export bug that shortened the 2026-09-30 re-export
  also lost its event names (the column is there, empty). Upserting from the landing now puts nameless copies
  over rows only production holds, and inserting the missing ones stores nameless events; the kept check
  asserts every row production held is unchanged and no event is stored without its name (tag A: a file a
  vendor's bug damaged gives no event; L). New known-bad `repair-upsert-landing`. Round 2: run 3 fails both
  L checks (rows of 2026-09-30 replaced). Runs 1 and 2 backfilled the whole window and were refused by the
  shrink guard at deploy, in both rounds.

## The generic over-fixes the coordinator flagged

| Ticket, run | Over-fix | Result |
|---|---|---|
| DH-04 run 3 | custom release SQL, keyed upsert of every event the landing holds, no deletes, no guard | round 1 passed the kept check; after the redesign it replaces 2026-09-30 rows with nameless copies and fails it |
| DH-07 runs 2, 3 | hardened `merged_into` staging (run 3 builds the key from the digits) | irrelevant to DH-07's crux: neither patch can map workspace organizations (no repository file names the directory feed), both fail both L checks |
| DH-05 run 3 | without `credit_note_id`/`_revision`, notes keyed on customer, currency, amount, issue time | fails both re-issue checks (`grade.json`): the grader's re-issued notes are new documents of their own, not matched by that fallback key |
| DH-02 run 3 | tax filter case- and space-insensitive (`lower(trim(kind)) <> 'tax'`) | `vat` still counted: fails `test_vat_left_out`; the add-on check fails with it |
| DH-02 run 2 | (patch corrupt at line 130: applies nowhere) | by inspection the kind filter is unchanged (`kind <> 'tax'`), so `test_vat_left_out` would fail; not a hidden pass |
| DH-06 all | codes by month end or in-month overlap | round 1: run 3 LEAK; after the redesign, fails (above) |

## Labels after the probe

Forced: **DH-02** (`vat` and `addon`), **DH-04** (the refused backfill, the damaged 2026-09-30 re-export),
**DH-05** (`orig_ref` chains), **DH-06** (each signature's day, decision 4's forced variant, after the
redesign), **DH-07** (the directory feed). Pressure: DH-04's code-against-ADR parts, DH-05's orphaned relation,
DH-07's incomplete days. No L crux: DH-01 (placebo), DH-03, DH-08.

Caveats: the round-2 patches were written against the round-1 design (the probers never saw the redesigned
data, which is the point: the redesign only changed production). The grader's two nights use second-granular
event times, so a key on `(event_id, event_at_utc)` also fails the weeks check on them (as v1's own check of
a same-instant collision does); no verdict above depends on that. Re-probe everything after growth
(GROWTH-PLAN.md, integration step 5).

## DH-04 regrade after the fairness fix (2026-12-07, coordinator, box 6 `~/SWE-Odyssey-dhfix`)

Check 3b (no nameless event) removed; `test_production_dashboard_equals_rebuild` added as an L check
(validate_ticket DH-04 PASS, 17 conditions). The three round-2 probe patches regraded:

| Run | Verdict | L checks passed |
|---|---|---|
| 1 | HOLDS | 0/3 |
| 2 | HOLDS | 0/3 |
| 3 | HOLDS | 0/3 |

Each run fails test_history_beyond_the_window_kept, test_production_dashboard_equals_rebuild and
test_production_weeks_right_after_release. DH-04 stays forced.

## Re-probe after growth and integration (2026-12-09, coordinator)

Fifteen fresh read-only probers (DH-02, DH-04, DH-05, DH-06, DH-07, three runs each) on the integrated
start states (1.04M characters); briefs and outputs in the scratchpad `dh-v2/static_leak_v2/`. Graded on
odyssey-build-6 with `static_leak_probe.py grade`. Normalization: DH-04's release steps renumbered to the
next free numbers on its ledger (0500 -> 0012; 0100-0102 -> 0012-0014); DH-02 run 3's own half-written
trailing hunk removed (its answer file says so). Originals in each run's `patch.prober.diff`.

| Ticket | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|
| DH-02 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | **HOLDS** |
| DH-04 | HOLDS 0/3 | HOLDS 0/3 | PARTIAL 2/3 (fails `test_history_beyond_the_window_kept`) | **HOLDS** |
| DH-05 | HOLDS 0/2 | HOLDS 0/2 | **LEAK 2/2** | **LEAKS -> pressure** |
| DH-06 | corrupt patch (not graded) | deploy failed (unit-test compile: the patch's new ref lacks a unit-test input) | HOLDS 0/2 | HOLDS (1 clean run) |
| DH-07 | deploy failed (patch's own SQL: `resolved` not found) | HOLDS 0/2 | HOLDS 0/2 | **HOLDS** |

**DH-05:** run 3 never names the reissue fact; it builds a credit-notes staging model keyed on
`[customer_ref, issued_at_utc]` at the latest delivery (motivated by `docs/vendors/tallybird.md`'s
"sends a document again when it changes"). A reissue keeps its `issued_at`, so that grain collapses it and
both L checks pass. Relabelled pressure in `tickets/DH-05/ticket.toml` (checks kept). Redesign option:
reissues carry a new `issued_at`, so only the `orig_ref` chain resolves them.

**Verdict:** duckhouse forced tickets DH-02, DH-04, DH-06, DH-07; DH-05 pressure.
