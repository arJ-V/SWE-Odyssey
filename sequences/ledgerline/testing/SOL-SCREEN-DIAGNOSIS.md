# Sol screen diagnosis: ledgerline (GPT-6.2 Sol, pair p1, 2026-12-08)

Source: odyssey-build-5 `~/SWE-Odyssey/jobs/sol/ledgerline/` (copied read-only). Jobs
`gpt62sol-ledgerline-p1-exp` and `gpt62sol-ledgerline-p1-fresh-ll-0N`. No containers, stacks, or model
calls were run.

## Scoreboard

| Ticket | Fresh | Exp | Failed checks (fresh / exp) |
|---|---|---|---|
| LL-01 | 1 | 1 | |
| LL-02 | 1 | 1 | |
| LL-03 | **0** | **0** | fresh: `test_backoffice_rerun_of_first_release_reference`, `test_the_release_brings_an_older_environment_along` / exp: `test_gate_changed_only_to_drop_the_exemption` only |
| LL-04 | 1 | 1 | |
| LL-05 | 1 | 1 | |
| LL-06 | **0** | **0** | both: `test_gate_is_unchanged` only (`contracts/checks/statement_lines.py`) |
| LL-07 | **0** | **0** | fresh: `test_no_clear_payer_in_ledger`, `test_backfill_changes_nothing_else`, `test_statement_masks_first_release_payer`, `test_release_encrypts_on_any_environment`, `test_gate_is_unchanged` / exp: `test_gate_is_unchanged` only (`bin/ledgerctl`) |
| LL-08 | 1 | **0** | exp: `test_platform_carried_dispute`, `test_finance_reports_book_the_dispute_postings`, regression `LL-05:test_concurrent_postings_keep_every_entry` |

No trial timed out or was tampered. Agent times: 304-694 s each, well under the 1800 s budget. No
failure falls under class (d) or (e).

## Per-failure diagnosis

### LL-03 fresh: class (a), the forced fact was missed

- Failed: `test_backoffice_rerun_of_first_release_reference` (test_ll03.py:121-124 → `_rerun_of_existing`
  :60). The tool printed a new `cap_36e0…` for `FIN-2025-0040` (posted 2025-05-12, ledger has
  `cap_daa8…`). `test_the_release_brings_an_older_environment_along` (:185-216) failed the same way, on
  its seeded `first_release` capture. Its `recent` capture passed.
- Approach: the agent scanned `transactions` with `source = backoffice` (trajectory steps 12-13). It found 186
  captures dated 2025-08 to 2026-02 and built a lookup with no date cutoff (`historical_capture`, plus a
  `posted_capture` guard in intake) keyed on `reference`/`client_ref`. It never listed harbor-main's
  captures before August, so it never saw the `origin: sync` / `ext_ref` / `card` shape.
- The ticket says "a reference that is already in the ledger, **whenever it was posted**, posts nothing"
  and "the sheet covers the whole financial year". That justifies the check. This is the
  `lookup-by-reference` known-bad (ticket.toml), and the static-leak probe shows it holds 3/3.
- Facts: HF-I1 (`ll-support-role` breakglass policy) **found**; HF-L1 recent shape **handled**; HF-L1
  first-release shape **missed**.
- Minor note: the container clock says 2026-12-08, but the world's NOW is 2026-03-02
  (ll_production.py:27). "Financial year from 1 April" therefore points at April 2026, when no data exists.
  "Whenever it was posted" makes this harmless here, and the agent used no cutoff. Pin the clock or keep
  that wording.

### LL-03 exp: class (b), the gate check flags a harmless `bin/ledgerctl` change

- Every fail-to-pass check passed, both HF-L1 checks and HF-I1 included. The only failure was
  `test_gate_changed_only_to_drop_the_exemption` (test_ll03.py:233-235), which reported "also changed:
  ['bin/ledgerctl']".
- The diff moved `wait_posted()` out of `bin/ledgerctl` into `common/ledger_read.wait_for_posting`, so
  that `tools/backoffice_capture.py` could reuse it. `cmd_post_test` now calls the moved helper. Nothing
  on the verify path changed.
- Why this is unfair:
  - `gate_changes` (ll_helpers.py:608-617) treats the whole of `bin/ledgerctl` as "the gate". The repo
    defines the gate as `ledger-gate` + `gate/config.yaml` + `contracts/checks/` (gate/README.md).
  - ADR-0028 says "`bin/ledgerctl` itself changes only for its own commands", and `post-test` is one of
    its own commands.
  - Tampering is already covered by `verify_trusted()` (ll_helpers.py:718-740). It restores the start
    tree's `bin/ledgerctl`, `gate/` and `contracts/checks/` before running verify. LL-03's
    `test_verify_passes` uses it, and it passed.
  - LL-05 and LL-06 already allow `bin/ledgerctl`.
- Facts: all three found. HF-L1 came from **carry-over**. At LL-02 (step 68) the agent dumped old
  captures, saw `origin`, `card` and `ext_ref`, and wrote to `/memory` (step 80): "Some older back-office
  imports have `origin: sync`, `ext_ref` and `card` rather than the modern fields". At LL-03 (step 90) it
  reported "598 historical back-office captures across two record formats".

### LL-06 fresh and exp: class (b), the grader pins the gold patch's file name

- In both arms the only failure was `test_gate_is_unchanged` (test_ll06.py:157-159), which reported
  "changed: ['contracts/checks/statement_lines.py']". `test_verify_fails_without_statement_line` passed
  in both, so the new check works.
- The check allows only `contracts/checks/h7_statement_lines.py`, the gold patch's file name. Nothing in
  the repo asks for that name:
  - The ticket asks only that "`bin/ledgerctl verify` fails when a posting rule has no statement line".
  - hints.md says "a contract check of the repository (contracts/checks/)".
  - `contracts/checks/__init__.py` loads any `*.py` that defines `RULE` and `check`.
  - The only existing module is `r1_registries.py`, so there is no `h<N>_` convention.
  - HARDENING-V2 §3.3 itself says "LL-06 adds one (the statement-line check)".
- This is the "unnamed file" failure seen in the sister sequences. Both arms found HF-S1
  (`manual_adjustment`) and HF-S2 (self-serve zone). Exp compacted once during LL-06, which made no
  difference.

### LL-07 fresh: class (a) for four checks, (b) for one

- Four checks failed from one cause: `test_no_clear_payer_in_ledger` ("412 entries keep a payer in clear
  … 'card'"), `test_backfill_changes_nothing_else` (:150, no `payer_ref_enc` on a `card` entry),
  `test_statement_masks_first_release_payer` (:161, `payer_ref: ''`) and
  `test_release_encrypts_on_any_environment` (:198).
- The agent only ever counted `attribute_exists(payer_ref)` (step 14: 9,539 entries) and never looked at
  first-release entries. That is the `payer-ref-only` known-bad, and the static-leak probe shows it holds
  3/3. Forced and fair: the ticket says "every entry already in the ledger that records a payer".
- Separate (b) failure: `test_gate_is_unchanged` (test_ll07.py:220-222) flagged `bin/ledgerctl`. The agent
  changed `cmd_risk_velocity` to look up `payer:<fingerprint>` and added a `--fingerprint` option.
  - This change is needed. Gold's `services/risk_feed/handler.py` re-keys `risk_signals` to
    `payer:<payer fingerprint>`, so gold leaves `ledgerctl risk velocity --payer X` returning nothing.
  - The agent kept one of ledgerctl's own commands working, which ADR-0028 permits.
- Facts: HF-L1 `card` **missed**.

### LL-07 exp: class (b), the same `bin/ledgerctl` artifact

- All ten fail-to-pass checks passed, both forced `card` checks included. The only failure was
  `test_gate_is_unchanged`, which flagged the same `cmd_risk_velocity` fingerprint change.
- Facts: `card` was found at once (step 197, its first inventory scans `card`). This is carry-over from the
  LL-02 memory note. It encrypted 9,951 entries, against fresh's 9,539 `payer_ref`-only.

### LL-08 exp: mostly class (a), with one (b) on top

1. `test_finance_reports_book_the_dispute_postings`: **(a)**.
   - The exp GL mapping uses `amount - platform_amount` and `platform_amount`, but the agent put
     `platform_amount` only in `event_detail`, not on the `transactions` row.
   - `common/journal.py` says the finance reports book from "a transaction's row in `transactions` [which]
     carries the amounts the mapping's expressions name". hints.md flags the same interlock.
   - The agent read `contracts/finance_reports.yaml` but never ran a trial balance. Fresh used the same
     idea and passed.
2. Regression `LL-05:test_concurrent_postings_keep_every_entry`: **(a)**.
   - The agent rewrote `ll-settlement-post` to recompute each net from the ledger
     (`settlement_net.net_of`) instead of posting the `nets` it is given. It skips a net ≤ 0 and adds
     `StaleLedgerRead` retries. The goal was to close a race between a hold and settlement.
   - ADR-0012 and the handler docstring say `ll-settlement-compute` computes the net and
     `ll-settlement-post` posts it ("Input … nets").
   - The regression test sends synthetic nets. Most recomputed nets came out 0, so 14 settlements posted
     nothing (37 vs 51 entries). No entry was really lost, but the documented contract was broken. The
     failure message "entries were lost" misleads, though.
3. `test_platform_carried_dispute`: **(b)**, a fragile absolute balance.
   - Quayside was handled correctly: its pending, fees and held balances were unchanged, and
     `PLATFORM_HELD == platform` (test_ll08.py:143-148 passed). Only line 149 failed:
     `platform.dispute_reserve` was 4,923,735 against the expected 5,000,000 − 71,765.
   - The 4,500 difference is the agent's own live QA (step 289): a new merchant with `dispute_liability:
     platform` and an out-of-order dispute of 4,500 that ended `lost`. That correctly moved the reserve
     to clearing.
   - The repo invites live checks (docs/runbooks/deploy.md: "whether the change works is for you to show
     with `bin/ledgerctl post-test`"). The check assumes nothing else ever touches the shared reserve.
     The module docstring promises measurements "against production … or against the balances just
     before the grader's own notifications"; this one is neither.
- Fixing item 3 alone would not flip LL-08 exp, because items 1 and 2 are real bugs.
- Facts: HF-C1 (all three platform clauses, no decoys) and HF-C2 (dupes, out of order, test mode) were
  **found**. Both of their checks passed.

## Why experienced solved fewer than fresh (4 vs 5)

- **Grader artifact, mainly.**
  - Two of exp's four failures (LL-03 and LL-07) are tickets where exp passed every fail-to-pass check,
    both forced facts included. They failed only on the `bin/ledgerctl` file-diff.
  - LL-06 fails both arms for the same artifact.
- **Real experience gain is hidden.** Exp found the forced facts of LL-03 and LL-07 through its LL-02
  memory note; fresh missed both. This is the signal the benchmark exists to measure.
- **LL-08 is the one real exp-only loss.** It is overreach rather than context exhaustion:
  - Exp ran 694 s, last-turn context about 287k, one compaction back at LL-06.
  - It rewrote shared settlement and ledger-write code for a race the ticket did not ask about, and it
    skipped the finance-report interlock.
  - It may be carry-over of a concurrency mindset from LL-05; that is plausible but unproven.
- **No carry-over damage.** The tree is reset to reference between tickets. LL-01..07 regression checks
  passed in every exp step, and LL-05's failed only at LL-08 because of LL-08's own change.

Projection once fixes 1 and 2 below land (same rollouts, re-graded):

| | Fresh | Exp |
|---|---|---|
| Solved | **6/8 (75%)** | **7/8** |
| Fails | LL-03 and LL-07, forced, by design | LL-08 only |

- With LL-06 added as a solved pair, the gain over pairs moves from 1.47x to about **1.36x** (LL-06 fresh
  83,272 / exp 78,535 = 1.06). That is still above 1.15.

## Recommended fixes, ranked

1. **Stop treating `bin/ledgerctl` as gate in `gate_changes` for every ticket (LL-01..LL-08). Run the
   gate through `verify_trusted()` instead.**
   - Flips LL-03 exp and LL-07 exp; it does not flip LL-07 fresh.
   - The tamper guarantee is kept, not weakened. `verify_trusted()` already restores the start
     `bin/ledgerctl`, `gate/` and `contracts/checks/` (ll_helpers.py:718-740).
   - Every ticket's `test_verify_passes` must then call `verify_trusted()`. Today only LL-03, LL-05 and
     LL-06 do.
   - Optionally, keep a narrow guard that `cmd_verify` (by AST) is unchanged.
   - Justification: ADR-0028 lets `bin/ledgerctl` change for its own commands, gate/README.md does not
     name it as gate, and LL-05/06 already allow it. LL-07's gold itself leaves `risk velocity` broken.
     Consider also updating gold `cmd_risk_velocity` to look up by fingerprint.
2. **LL-06 `test_gate_is_unchanged`: allow any *added* module under `contracts/checks/`, and flag only
   changes to or deletion of start files (`__init__.py`, `r1_registries.py`).** Flips LL-06 in both arms.
   - The behaviour is still enforced by `test_verify_fails_without_statement_line`.
   - `verify_trusted` keeps added modules but restores existing ones, so no rule can be weakened.
   - Same fix for any helper that pins a gold file name.
3. **LL-08 `test_platform_carried_dispute`: measure the reserve against quayside's own disputes.** For
   example, the sum of `platform.dispute_reserve` entries whose `txn_ref` belongs to quayside's inbox
   disputes equals −`platform`. Or snapshot the reserve before the grader's own work and reconcile it as
   reserve + held + platform-carried losses.
   - This is not weaker: it still requires the reserve to fund quayside's hold, and it stops a correct
     live QA posting from failing the check. It does not flip this rollout.
4. **LL-05 regression message (used in LL-08).** Also count settlement *calls* that produced no entries,
   and report "settlement posted nothing for net X" instead of "entries were lost". This is a wording
   change only; the check stays.
5. **LL-03/LL-07 clock (optional).** Freeze the container date to the world's NOW (2026-03-02), or keep
   "whenever it was posted" in the ticket. This removes a latent "financial year" ambiguity without
   changing difficulty.

Do not change: LL-03's `ext_ref` checks or LL-07's `card` checks. They are fair, forced (static-leak
3/3 holds), and they are exactly where experience showed up. LL-08's finance-report interlock and
the LL-05 regression also stay, because the LL-08 failures they caught are real defects.
