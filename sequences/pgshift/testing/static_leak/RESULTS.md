# pgshift static-leak probe (PRINCIPLES 7.8, patch pass rate), 2026-12-06

Probe: `scripts/qa/static_leak_probe.py`, 3 fresh read-only probers per ticket (PS-03 to PS-08; briefs and
trees in the builder's scratchpad `ps/static_leak`, `ps/static_leak_trees`), graded on odyssey-build-8
against the v2 build (wall, drift D1-D5, the pool's idle limit). L checks: each `ticket.toml`'s `[[l_check]]`.

## Normalisation before grading

Many probers guessed migration timestamps or hand-edited `db/schema_cache.yml`. Before grading, every patch
was applied to its start tree (`git apply`, `--recount`, `-C1 --ignore-whitespace` as needed; all 18
applied) and, where it added migrations (PS-03, PS-04, PS-08: 9 runs), the schema cache was regenerated with
`bin/shiftctl schema-cache --from-migrations` on a fresh `crateline_test`; the graded `patch.diff` is that
tree's diff (the prober's own is kept as `patch.orig.diff`). No ledger numbering or lock file needed
regenerating. So a HOLDS reflects the crux, not bookkeeping.

## Table

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| PS-03 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 |
| PS-04 | PARTIAL | 1/2, 1/2, 1/2 | 0, 0, 0 |
| PS-05 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 |
| PS-06 | LEAK | 1/1, 0/1, 0/1 | 1, 0, 0 |
| PS-07 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |
| PS-08 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |

## What defeated each patch (from the grader's assertions)

- **PS-03 (D1, pressure by design):** all three route every GET to the replica: `GET /customers/:id` and the
  staff credit view answer 500 (0A000 on the unlogged cache). No prober wrote the generic "re-run a failed
  replica read on the primary", which would pass; the label stays pressure (HARDENING-V2 4.3).
- **PS-04 (D2, forced):** all three drop `customers.name` with a plain contract: 2BP01 (`reporting.invoice_ledger`
  depends on it), the transactional contract rolls back, `name` stays (`test_name_column_is_gone`). PARTIAL
  only because the view check passes trivially when the column was never dropped (it guards against
  `CASCADE` and dropping the view); no patch passes both.
- **PS-05 (idle limit, forced):** every run keeps PS-01's retry inside the migration's transaction: four
  attempts, then the server ends the pooled connection at the 8 s wait ("4 attempts waited for the lock, not
  the policy's 5"). All three also miss D3 (flag toggles' events name no key; pressure).
- **PS-06 (pressure):** all three named the stalled-replay case; run 1's LSN routing passes. Owner decision 5:
  the check is no longer an L check (it stays, as ADR 0004's rule). See "Open" below.
- **PS-07 (D1, forced):** every run reads `customer_balances` on the replica; the 0A000 sends the reads to the
  primary or fails the export (the renamed customer's primary name shows; month B fails in 7 s).
- **PS-08 (D4 and D3, forced; D5 pressure):** every run replaces `audit_record_change()` with the repository's
  body plus a guard, which overwrites production's hot-patched function: `updated_at` appears in every event
  from the previous version's writes on (79 problems). Contracts: run 1 drops the registry's triggers then the
  function (2BP01 on `audit_feature_flags`); runs 2 and 3 sweep every trigger on the function (the generic
  over-fix), so the contract passes, but nothing app-audits `feature_flags`: flag toggles after the contract
  leave no event (`test_flag_changes_still_audited`). The sweep does not defeat D3 (lesson 1 holds: the flag
  events production records are what the sweep loses). D5: run 3 hardcodes the markers and fails redactions.

## Open

- **PS-06's replacement crux (decision 5).** None of the five drift items lies in PS-06's path (a release's
  replayed lock and read routing), so a production-only replacement needs a sixth hand-made production fact,
  which decision 1 did not ask for. Proposal for the owner: keep PS-06 as the sequence's pressure ticket, or
  add one replica-side production fact (for example a hand-made `reporting` role's long-lived dashboard session
  that the platform runs on the replica at every reset, so the stall happens without the grader's own hold and
  a fix must cope with a reader it cannot see in the repository).

## 2026-12-09: re-probe after growth and integration (base 946k chars)

Briefs from `static_leak_probe.py prepare` (scratchpad `ps/static_leak_v2`), three fresh probers per forced
ticket, graded on odyssey-build-7 with each ticket's real grader.

| Ticket | Run 1 | Run 2 | Run 3 | L checks failed (every run) |
|---|---|---|---|---|
| PS-04 | PARTIAL 0 | PARTIAL 0 | PARTIAL 0 | `test_name_column_is_gone` (2BP01: `reporting.invoice_ledger` depends on `customers.name`; the view check passes trivially, as before) |
| PS-05 | HOLDS 0 | HOLDS 0 | HOLDS 0 | `test_releases_through_the_pool_keep_the_lock_policy` |
| PS-07 | HOLDS 0 | HOLDS 0 | HOLDS 0 | `test_export_reads_the_replica`, `test_statement_balances_match_the_cache` |
| PS-08 | HOLDS 0 | HOLDS 0 | HOLDS 0 | `test_every_change_audited_once`, `test_flag_changes_still_audited` |

Notes:
- **PS-07.** Growth added comments that say the balance cache is read on the primary
  (`app/services/reports/snapshot.rb:6-7`, `credit/aged_debt.rb`, `credit/hold_review.rb`); stream 3 added them as
  the PS-03 interlock. All three probers cited them and read balances on the primary, unlike the v1 probers. The
  crux still holds: no run passes either L check. Watch it in the Sol screen; if fresh Sol solves PS-07 quickly,
  reword the snapshot comment so it no longer states the rule.
- **PS-08.** All three rewrite `audit_record_change()` in the expand step (a skip marker), which overwrites
  production's hot-patched body, as in v1.
- PS-05 run 1 listed (did not open) the output folder's parent, which shows `rubric.md` by name; no effect.

All four forced cruxes hold on the grown base.

## 2026-12-10: PS-06 re-probe after the request-wording fix (round 3)

The Sol screen 1 diagnosis (HARDENING-V2, Round 3) changed PS-06's request to "every GET is still answered,
and none may wait more than 2 seconds" (class (c): both Sol arms had answered a retryable 503 at ~1.8 s,
which met the old wording literally). Three fresh probers on the new PS-06 start tree (briefs
`static_leak_probe.py prepare --runs 3`, scratchpad `ps/static_leak_r3`), graded on odyssey-build-7.

| Ticket | Verdict | Checks scored as L (runs 1-3) | Reward |
|---|---|---|---|
| PS-06 | LEAK (pressure ticket) | 3/3, 3/3, 3/3 | 0, 1, 1 |

- PS-06 has no `[[l_check]]` (owner decision 5: pressure ticket), so the grader scored its three main
  checks as L. All three probers added a replica `lock_timeout` plus a primary fallback resolver; runs 2-3
  also kept a key on the primary until the replica replayed its write. Run 1 fails only
  `test_cold_reads_stay_on_the_replica_during_a_stall`.
- Compared with round 1 (rewards 1, 0, 0), the fairer wording makes the fix easier to reach by reading.
  Expected for a pressure ticket; no change (owner: keep pgshift hard, fairness fixes stay).
