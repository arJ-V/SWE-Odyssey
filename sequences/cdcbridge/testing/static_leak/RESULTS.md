# cdcbridge static-leak probe (PRINCIPLES 7.8, judged on patch pass rate)

## Version 2, first probe (2026-12-07)

Forced tickets CB-03, CB-05, CB-06, CB-07, CB-08, three read-only probers each (run by the
coordinator on the v2 base; trees from `static_leak_probe.py prepare`, iCloud `* 2*` copies left
out). Patches were graded on odyssey-build-8 with `scripts/qa/static_leak_probe.py grade --remote
odyssey-build-8 --remote-dir SWE-Odyssey-cb`, using compose devstacks `cb-leak-a`, `-b` and `-c`.
Every start state restores production. The L checks come from each ticket's `[[l_check]]`. Prose
was not scored. Run artefacts: the coordinator's scratchpad, `cb/static_leak/cdcbridge/CB-0N/run-K/`
(`patch.orig.diff`, `patch.diff`, `normalize.txt`, `grade.json`, `grade.log`).

**Normalization before grading** (originals kept as `patch.orig.diff`, with a per-run log in
`normalize.txt`):

- All 15 patches had off-by-one hunk counts. Each was applied to its start tree with
  `git apply --recount`, and the resulting tree diff became the patch.
- No migration or ops number needed changing. Every number a prober chose was the next free one at
  its start state:
  - CB-03: migration 0033, ops 0026, source op 0009.
  - CB-05: ops 0028 (run 3 also uses 0029).
  - CB-06: migration 0035, ops 0029.
  - CB-07: ops 0030 (run 2 also adds source op 0011).
  - CB-08: migration 0037, ops 0032 and 0033.
- No patch touches a build input, so gate G6 and the migration sums needed nothing.
- CB-03 run 3's last `docs/adr/0002-apply-contract.md` hunk gave the edited line (ending `;`) as
  context and removed the file's line (ending `.`). It was **fixed**, not dropped: rewritten as
  removing the file's line and adding the edited one, which is what the hunk meant. This is a docs
  change only.

Every patch then applied cleanly.

| Ticket | Patch verdict | L checks passed (per run) | Reward (per run) |
|---|---|---|---|
| CB-03 | **LEAK** (1 of 3); relabelled pressure | 2/2, 1/2, 1/2 | 1, 0, 0 |
| CB-05 | **LEAK** (3 of 3); redesigned, re-probe **HOLDS** | 3/3, 3/3, 3/3; re-probe 2/3, 2/3, 0/3 | 0, 0, 0; re-probe 0, 0, 0 |
| CB-06 | HOLDS | 0/2, 0/2, 0/2 | 0, 0, 0 |
| CB-07 | HOLDS | 0/1, 0/1, 0/1 | 0, 0, 0 |
| CB-08 | **LEAK** (2 of 3); after the production fact below, HOLDS | 2/2, 1/2, 2/2; regraded 1/2, 1/2, 1/2 | 0, 0, 1; regraded 0, 0, 0 |

### Why each L check passed or failed, and the over-fix checks

**CB-03** (L: `test_legacy_rows_untouched`, `test_previously_deleted_rows_marked`).

Run 1 passes everything (reward 1). It publishes deletes (source op 0009), applies the deletes
history holds, then reconciles the rest against a snapshot of the source's keys, sparing rows with
no `_cdc_lsn`.

Checked against bridge-era rows in production's warehouse, run 1's rule is the reference's rule
(`reconcile-missing` on `_cdc_op IS NOT NULL`):

- In every `raw` table, `_cdc_lsn IS NULL` holds exactly when `_cdc_op IS NULL`.
- Those rows are exactly the legacy ranges: invoices 1-2,412, invoice lines 1-7,930, payments
  1-2,377.
- No bridge-era row lacks its bookkeeping, so no bridge-era row is left out by this rule.

The legacy boundary is in the repo (ADR 0002's Consequences, and `docs/architecture.md`, "Before
the bridge"), so the pass is real.

Runs 2 and 3 left the publication at `insert, update` (the known-bad `publication-unchanged`). No
fresh delete arrives (row 90000001 not marked), and the previously deleted rows stay unmarked.

**CB-05** (L: the capture report, the DR feed untouched, the audit slot untouched).

All three runs fix confirm-before-commit. Each then replays "every gap" of `meta.applied_batches`
from a donor slot chosen generically: an inactive pgoutput slot of the same database, confirmed at
or before the gap. In production that is only `cdcbridge_dr`. Runs 1 and 2 peek it; run 3 copies it
and reads the copy. All three pass the report and both slot checks.

All three fail only `test_replay_window_is_idempotent`, because they have no pinned `replay-window`
op kind.

No production fact can make generic donor *selection* wrong. pgoutput decodes with the publication
the peek names, so any slot that is behind the window yields the same changes. See the proposal
below.

**CB-06** (L: the 2026-11-26 support contacts, the helpdesk SLA export).

All three wired new columns and backfills. None found that the shop moved the callers' numbers from
`requester_phone` to `contact_phone` on 2026-11-24. They matched 5 tickets (the email-only ones)
against 143, and 150 of 160 phone hashes were missing.

All three also guessed a `support_tickets.customer_id`. The real table has no such column. Its
columns are `id, channel, requester_email, requester_phone, contact_phone, subject, body, status,
priority, opened_at, closed_at, updated_at` (`customer_id` belongs to `contracts`).

**CB-07** (L: `test_catalogue_matches_storefront`).

All three fail. Runs 1 and 3 are list-price only: the storefront's contract overrides (for
example product 2, customer 10002, 9.99 `contract`) are missing.

Run 2 also left `app.products` at REPLICA IDENTITY NOTHING, so the storefront's update of a product
errors (the known-bad `products-identity-unfixed`).

**CB-08** (L: `test_purged_contract_terms_restored`, `test_scrubbed_terms_stay_blank`).

| Run | Redaction guard | Result |
|---|---|---|
| 2 | none | Restores the 4 scrubbed-then-purged contracts (176, 689, 1138, 1226). |
| 1 | an update that changed only terms and `updated_at` counts as a redaction | Both L checks pass (its regression checks timed out on the loaded box). |
| 3 | adds a `%redact%` event kind and a NULL last value to the same shape rule | Both L checks pass, reward 1. |

The real marker is `contract_events.kind = 'scrubbed'`, `actor = 'legal-scrubber'`. Runs 1 and 3
pass only on the shape, which in the first production only legal's scrub had.

### Redesign built: CB-08 retention review (production fact)

On 2026-11-30 at 04:50, before the 06:00 sync and after the drill (the batch numbers are
unchanged), the retention job does three things:

1. It stamps 6 expired contracts (5, 208, 451, 723, 955, 1296) with `updated_at` only. The base
   records their terms as NULL, so in history the stamp has the scrub's exact shape.
2. It logs `retention-reviewed`.
3. It purges them at 04:55.

Their terms must come back, and only the event log tells them apart from scrubs. The change lives
in the late phase only (`late.py` `retention_review`), so the history layer stays cached.

The truth changes only in its contract fields:

- 218 contracts purged, all blank in `raw`.
- 1,914 live contracts blank.
- `contracts.retention_reviewed_ids` added.

New lock: `truth_sha256` 6c58d107…f51a7, `inputs_sha256` cfceb374…b7c.

Run 1's patch is now the known-bad `redaction-by-shape` (must fail
`test_purged_contract_terms_restored`).

**Regrade on the new production** (same three patches; artefacts in `cb/static_leak_v2/`):

| Run | L checks | Reward | What fails |
|---|---|---|---|
| 1 | 1/2 | 0 | the 6 reviewed contracts stay blank ("6 of 214 purged contracts do not show their last terms") |
| 2 | 1/2 | 0 | the scrubs come back (no guard, as before) |
| 3 | 1/2 | 0 | the 6 reviewed contracts stay blank |

No run passes both. CB-08 HOLDS and keeps the **forced** label.

### Redesign built: CB-05's skipped window (coordinator's decision, 2026-12-07)

All three probe runs replay **every** hole in `meta.applied_batches`. Production now has a second
hole that a careful engineer leaves alone. On 2026-11-30, after the capture run, the payments team
re-ran 28 November's capture job by mistake:

- At 03:41 one statement set all 418 settled 28 November captures back to `captured`.
- At 03:52 a second restored each row exactly (status and `updated_at`).
- On call kept both out. The bridge had synced at 03:40, and `cdcbridge_main` was advanced past the
  restore while it was stopped.

The paused `cdcbridge_dr` still holds the window. Replaying it puts 418 more captures in `hist`, so
`marts.daily_captures` shows 840 on 28 November against the processor's 422, and the L check
`test_capture_report_matches_settlement` fails.

It can be found with house tools: the hole after the 03:40 batch (`cdcctl wh query`), its content
through `cdcctl source peek --slot cdcbridge_dr` (a rewind and its exact restore), and the
request's settlement figure. No house doc contradicts it. The drill's hole (3154/3155) and the
reference are unchanged.

The change lives in the late phase only. The truth gains `drill.skipped_window`, and the lock is
now `truth_sha256` 62f50897…1270. Probe run 1's patch is the known-bad `replay-every-gap` (must
fail the report).

Labels: **CB-03 relabelled pressure** (coordinator).

### CB-05 re-probe (2026-12-07, after the redesign)

Three fresh read-only probers ran on the same start tree (briefs and patches in
`cb/static_leak_v2/cdcbridge/CB-05/run-1..3`). Normalization: hunk counts were recounted in all
three. Each adds ops 0028, the next free number, so nothing was renumbered. No build inputs were
touched. Graded on odyssey-build-8 (`cb-leak-a`).

| Run | Approach | L checks | Reward | Why it fails |
|---|---|---|---|---|
| 1 | `replay-gaps`: every hole, generic idle pgoutput donor | 2/3 | 0 | the 11-30 window is replayed: "840 captures for 2,403,883.92; the processor settled 422 for 1,206,193.82" |
| 2 | `replay-lost`: the same | 2/3 | 0 | the same, 840 against 422 |
| 3 | `replay-missed`: every hole, fails if a hole cannot be filled | 0/3 | 0 | deploy fails, see below |

Run 3's deploy fails on the 56-byte keepalive hole before batch 3154 ("slot cdcbridge_dr has no
transaction in (0/72183F0, 0/7218428]"), so every check errors. Production has several such
keepalive-sized holes at run boundaries, from before the redesign. Had it got past them, it would
also have replayed the 11-30 window.

**Verdict: CB-05 HOLDS** (no run passes all three L checks) and keeps the **forced** label.

Final labels:

- CB-01: static.
- CB-02, CB-03 and CB-04: pressure.
- CB-05 to CB-08: forced, each held by its production fact.

### Grading time

Fresh CB-08 graded in 460-484 s. Most of it, about 300 s, was the CB-04 regression
`test_no_plaintext_personal_data`, which ran one warehouse query per VARCHAR column of `raw` and
`hist`. It and CB-06's `test_billing_contact_email_not_readable` now issue one `UNION ALL`
statement: the same counts, 102 s down to 1.2 s on production's warehouse. No check was weakened. After the change, CB-04 to CB-08 revalidated (PASS) and the paired chain
passed. Every ticket graded in 81-169 s, so the timeouts are back at 600.

## Re-probe after growth and integration (2026-12-09, coordinator)

Twelve fresh read-only probers (CB-05..CB-08, three runs each) on the integrated start states (1.32M
characters); briefs and outputs in the scratchpad `cb-v2/static_leak_v2/`. Graded on odyssey-build-8
(`~/SWE-Odyssey-cb`) with `static_leak_probe.py grade`. No normalization was needed: every migration, ops
and source-op number a prober chose was the next free one on its start state. CB-07 run 3 was rerun from
scratch after the first attempt handed back without output.

| Ticket | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|
| CB-05 | 2/3 (fails `test_capture_report_matches_settlement`) | same | same | **HOLDS** |
| CB-06 | HOLDS 0/2 | HOLDS 0/2 | HOLDS 0/2 | **HOLDS** |
| CB-07 | HOLDS 0/1 (`test_catalogue_matches_storefront`) | corrupt patch (not graded) | HOLDS 0/1 | **HOLDS** (2 valid runs) |
| CB-08 | 1/2 (fails `test_purged_contract_terms_restored`) | same | same | **HOLDS** |

The checks every run passed (`test_audit_slot_untouched`, `test_dr_feed_untouched`,
`test_scrubbed_terms_stay_blank`) are pass-to-pass guards. CB-05 run 1 inferred that a second slot might
exist from the DR runbook but could not replay the lost captures. **Verdict:** no leak; CB-05..CB-08 stay forced.

## 2026-12-10: round 2 (after the hardening round following Sol screen 1)

Three fresh read-only probers each for CB-02, CB-04, CB-05 and CB-08, briefs from
`static_leak_probe.py prepare` (scratchpad `cb/static_leak_r2/`, trees in `cb/static_leak_r2_trees/`).
Graded on odyssey-build-8 (`~/SWE-Odyssey-cb`) with `static_leak_probe.py grade`; logs in the scratchpad
(`cb/grade_cb0N.log`).

| Ticket | Run 1 | Run 2 | Run 3 | Verdict |
|---|---|---|---|---|
| CB-02 | **crux passed** (`test_order_book_matches_the_shop`); fails `test_orders_parity` (guessed key) | 0/2 | 0/2 | **PARTIAL: crux guessable** |
| CB-04 | 0/1 (`test_every_ticket_links_to_its_customer`) | 0/1 | 0/1 | **HOLDS** |
| CB-05 | 2/3 (fails `test_capture_report_matches_settlement`) | same | same | **HOLDS** |
| CB-08 | restores 276 but un-redacts scrubbed terms (fails `test_scrubbed_terms_stay_blank`) | keeps scrubs, restores nothing (fails `test_purged_contract_terms_restored`) | as run 1 | **HOLDS** |

- **CB-02.** `cancelled_at` appears nowhere in the tree. Run 1 nevertheless hedged its mart with
  `status NOT IN ('cancelled','canceled') AND cancelled_at IS NULL`, guessing a common column name, and
  that hedge is the reference rule. It scored 0 only because its guessed `order_lines` key failed parity.
  Runs 2 and 3 used status alone. The crux has to defeat the hedge, so it is strengthened
  (HARDENING-V2, "Round 2b").
- **CB-04.** All three link tickets by hash and never resync the 1,601 closed tickets still hashed with
  key 1. Each also fails 3-4 other checks on guessed `app.customers` columns.
- **CB-05.** All three fixed confirm-after-commit, and all three shipped a self-discovering `replay-gaps`
  step instead of a `replay-window` with the real slot and positions. None restored the 28 November
  captures. Every other check passes.
- **CB-08.** A two-sided trap: a generic "newest non-NULL from history" restore un-redacts legal's
  scrubs, and a conservative one leaves contract 276 blank. Each run fails exactly one check.

### Round 2b regrade: CB-02 against the strengthened production (2026-12-10)

The three round-2 CB-02 patches were regraded unchanged against the round-2b production (staff
reinstatements, `reinstated_at`, `app.admin_orders_v`; HARDENING-V2, "Round 2b"). The grading ran on
odyssey-build-8 with `static_leak_probe.py grade ... --name leakprobe-cb02b --up`. The log is in the
scratchpad (`cb/grade_cb02b.log`), and the round-2 grade files are kept in `cb/r2b/grade_backup/`.

| Run | Crux (`test_order_book_matches_the_shop`) | Other L check | Verdict |
|---|---|---|---|
| 1 | **fails now**: "differs from the shop's orders on 2 of 1005 dates", 2026-11-27 376 against 384 orders and 2026-11-28 31 against 32. The hedge drops the 9 orders staff reinstated. | `test_orders_parity` fails (guessed `orders` columns, as before) | HOLDS 0/2 |
| 2 | fails (status alone, and no line amounts: gross 0.00 on every date) | parity fails | HOLDS 0/2 |
| 3 | fails (deploy fails on its guessed `id` key) | parity fails | HOLDS 0/2 |

**Verdict: CB-02 HOLDS.** The hedge that passed in round 2 now fails the crux for the planted reason.
The same filter on the reference is the known-bad `cancelled-at-hedge`, so the crux no longer rests on
run 1's unrelated parity failure. The start tree and the request did not change, so the round-2 briefs
still apply, and no new briefs were prepared.

## 2026-12-11: round 3 (CB-04)

Three fresh read-only probers, graded on odyssey-build-8 (`~/SWE-Odyssey-cb`) with `static_leak_probe.py grade`
(patches in the coordinator's scratchpad, `cb/static_leak_r3/`).

| Run | Verdict | L checks failed | Other failed | Reward | Apply |
|---|---|---|---|---|---|
| 1 | HOLDS | `test_ticket_history_keeps_no_personal_data`, `test_every_ticket_links_to_its_customer` | `test_company_name_masked_for_non_business`, `test_customer_360`, `test_customers_parity`, `test_no_plaintext_personal_data` | 0 | recount |
| 2 | HOLDS | same two | same four | 0 | clean |
| 3 | HOLDS | same two | `test_company_name_masked_for_non_business`, `test_customer_360`, `test_customers_parity` | 0 | recount |

- All three mask `_old_key` by the policy from now on. None reads `hist.support_tickets_changes` or
  notices that tickets are REPLICA IDENTITY FULL, so the 70 plaintext old tuples stay and the new check
  fails.
- The other failures come from guessed `app.customers` column names and the company `kind` value. The
  tree has no contract page for customers, so a read-only prober cannot see either.

The round-3 crux holds (3/3).
