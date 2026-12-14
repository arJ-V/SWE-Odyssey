# LL-05 probe answer: balances drift from entries

## 1. Root causes

1. **The ledger writer never enforced the sequence condition ADR-0006 requires. Concurrent writes to one ledger account overwrite each other's entry, and both amounts still go into the balance.**
   - `docs/adr/0006-sequence-allocation.md:13-15`: "that transaction is conditioned on `next_seq` still being the value that was read. A writer that loses the race reads again and retries."
   - `common/ledger_write.py:115`: `cursor = _next_sequences(accounts)` reads `next_seq`. Nothing checks it again afterwards.
   - `common/ledger_write.py:128`: `operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})`. The Put has no `ConditionExpression`, so a Put on an existing `(account_id, seq)` replaces that entry.
   - `common/ledger_write.py:141`: `"UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",`. There is no `ConditionExpression` on `next_seq`, and both writers' deltas are ADDed.
   - Result: two writers that read the same `next_seq` both commit. The later entry replaces the earlier one, and the balance holds both amounts. That is why the difference is "each time by the amount of one posting" and why the sequence still looks dense with no gap. With three writers interleaved, `next_seq` can also fall behind the highest `seq`, and the next posting overwrites again.
   - Where concurrency comes from ("however postings to an account arrive"): the FIFO queue serialises one merchant account (`services/poster/handler.py:3-5`, group = merchant account). But `services/settlement_post/handler.py:83` `ledger_write.post(entries, extra_ops=[("transaction", header), ("idempotency", record)], account_attrs=attrs)` writes the same `<account>.pending` ledger accounts from Step Functions, outside the queue, while captures and refunds are being posted. The `ledger_write` fault checkpoint (`common/ledger_write.py:116`, `delay_ms`) widens the window and makes it reproducible.
2. **The reconciler never closes a finding, and it can report a difference that isn't there (needed for "closes a finding it can no longer reproduce").**
   - `services/reconciler/handler.py:57-61` only ever calls `findings.record(finding)`. `services/reconciler/findings.py:14` always does `SET #status = :open ...`. Nothing sets any other status: `docs/runbooks/reconciliation.md:26` "A finding stays open until someone closes it."
   - `services/reconciler/handler.py:37-41` reads the balance and then sums the entries in a separate read. A posting that lands in between produces a one-posting difference that isn't real, and that finding stays open forever.
   - `services/reconciler/handler.py:29-33` makes a single `query` with no `LastEvaluatedKey` paging, so a large account would be under-summed.
3. **Nothing lifts finance's freeze when the accounts agree again.**
   - `common/holds.py` and `services/console/holds_api.py:74-83` only allow a manual `lift` through the console. `services/payouts/handler.py:50-52` skips any merchant with an active hold.
4. **There is no repair path for the entries already lost.** No tool or maintenance operation can add the lost entries back without moving money. `services/poster/maintenance.py:63-66` only has `annotate` and `register_identity`, and `ledger_write.amend()` only sets attributes on existing entries.

## 2. The patch

- **`common/ledger_write.py`**
  - `post()` now conditions each balances `Update` on `#next = :seen` (or `attribute_not_exists(#next)` for a new account) and each entry `Put` on `attribute_not_exists(#seq)`.
  - On `TransactionCanceledException`:
    - If a caller's tagged op failed its condition (idempotency, refund limit, settlement idempotency), it raises `TransactionRejected` as before.
    - If only its own ops failed, or a `TransactionConflict` occurred, it reads the sequence numbers again, rebuilds the transaction (callable extra ops get the new entries) and retries, up to `MAX_ATTEMPTS = 25`, with a small random backoff.
    - If an entry Put failed because a `seq` at or above `next_seq` is already taken (a counter left behind by an old overwrite), the allocation moves past `_last_seq()+1`, so the counter heals itself.
  - `_next_sequences` now follows `UnprocessedKeys`.
  - New `restore(account_id, entries)`. It reads the balances row, then the entries, then the row again; the two row reads must match. It only proceeds when the signed sum of the entries to restore equals `balance - sum(entries)` and none of them is present already. It appends them at `max(next_seq, max seq + 1)` with conditional Puts and `SET next_seq` conditioned on `next_seq` and `balance` being unchanged. The balance does not move. This lives in the one write module, so H6 still holds.
- **`common/ledger_repair.py` (new, read-only).** `report(ledger_account)` returns `account_id, merchant_id, balance, entries_sum, difference, next_seq, missing [{txn_ref, side, amount}], restore (full entries), unresolved, repairable`.
  - **Expected entries.** It looks at the merchant account's transactions (`by_account`) plus the merchant's settlements. Each one whose posting rule puts a leg on this role but which has no entry here is a candidate.
  - **Where a candidate's entry comes from.**
    - First choice: the idempotency record's `result.entries`, i.e. the entries exactly as written.
    - Otherwise: the rule's legs for the row's `amount`/`fee`. For a settlement, the net is the amount of its other leg in that merchant account. This is only used when the transaction's other entries match the rule.
  - **`repairable`** is true only when the missing entries exactly explain the difference.
- **`services/poster/maintenance.py`.** New maintenance operation `restore_entries` (`ledger_account`). It recomputes the report inside the poster and refuses (`missing_entries_do_not_explain_the_difference`) unless the account is repairable. It calls `ledger_write.restore()` with `note` and `restored_by` set to the maintenance txn_ref. Changes still go through the single ledger writer (ADR-0005/0018).
- **`bin/ledgerctl.d/repair.py` (new plugin, plus a README row).**
  - `ledgerctl repair --account <ledger account>` prints one JSON line: `account_id, balance, entries_sum, missing, applied` (plus `difference`, `unresolved`). It changes nothing and exits 0.
  - `--apply` submits the maintenance posting (`common/maintenance.submit`) with client_ref `repair:<acct>:<next_seq>`, then waits on the idempotency record.
    - It then reports `balance` and `entries_sum` after the repair, `missing` as it was before, `applied: true` and `restored` with the new seqs.
    - It exits 0 iff the account agrees afterwards.
- **`services/reconciler/handler.py` and `findings.py`.**
  - `measure()` reads the balance, then the entries (all pages), then the balance again, and compares only when the two balance reads match. That removes false findings.
  - A finding the reconciler can no longer reproduce is closed (`status: closed`, `closed_at`, `closed_by: ll-reconciler`, conditioned on `status = open`). A finding that comes back is reopened with a new `detected_at`. Findings now record `merchant_id`.
  - `release_holds()` runs after each pass. For every merchant that had findings and has none open, it checks whether there are active holds matching `holds.placed_for_reconciliation`. If so, it invokes the console job `hold.release_reconciled` as `finance-ops`. Failures are logged and retried by the next run.
- **`common/holds.py`.** New `placed_for_reconciliation(hold, ledger_accounts, closed_at)`. A hold matches only if:
  - `placed_by` starts with `finance`;
  - it was placed no later than the findings were closed;
  - its reason, case or restated reasons either name one of the ledger accounts that had findings, or match a reconciliation regex (reconcil, recon, drift, "balance … entries", "sum of the entries").
  - Risk holds and finance holds for other reasons stay.
- **`services/console/holds_api.py` and `jobs.py`.** New console job `hold.release_reconciled`. It is finance-only. It re-checks that none of the merchant's ledger accounts has an open finding, then lifts the matching holds through the existing `_change` (conditional Put, history and `console_audit`), with a note saying the lift was automatic.
- **`deploy/ops/0020_restore_lost_entries.py` (release step).**
  - For every merchant ledger account it runs `ledger_repair.report`.
  - It submits `restore_entries` for each repairable account (client_ref `0020-restore:<acct>:<next_seq>`, which is idempotent) and waits on the idempotency records. It fails only if the poster doesn't answer in time.
  - Accounts it can't explain are listed in the summary rather than failing the deploy.
  - It then invokes `ll-reconciler` on the restored accounts plus every account with an open finding. That closes the findings and lifts the holds as part of `python3 deploy/deploy.py`.
- **IAM.**
  - Poster: Query on `transactions` and its indexes.
  - Settlement-post: Query on `ledger_entries` (read-only, needed by `_last_seq`).
  - Reconciler: Query on `payout_holds` and its index, and `lambda:InvokeFunction` on `ll-console`.
  - Console: GetItem on `recon_findings`.
  - No new role can write `ledger_entries`, so H5 holds.
- **Docs.**
  - New runbook `docs/runbooks/ledger-repair.md` covering the cause, the fix, how to find and repair lost entries, and what happens afterwards.
  - `reconciliation.md` explains auto-close and the automatic hold lift.
  - ADR-0006 is amended (condition enforced, a seq is never overwritten, restore path).
  - ADR-0011 and ADR-0018 each get a bullet.
  - `data-model.md` adds `restored_by` and the new findings fields.
  - The `fault-injection.md` checkpoint row is updated.

## 3. Confidence

- **Cause 1 (unconditioned write, settlement racing the poster): high.** The code contradicts its own ADR, and the symptom (exactly one posting, no gap) is exactly what an overwrite produces. Whether the production pair was capture vs settlement or something else, the fix in `ledger_write` covers every writer.
- **Retry and floor logic: medium-high.** It depends on the emulator returning `CancellationReasons` in item order, as DynamoDB does. If the emulator returns none, the commit surfaces as `TransactionRejected([])`, the poster retries it through SQS, and an entry is still never overwritten.
- **Cause 2 (reconciler never closes, inconsistent read): high** for closing. The reconciler's false findings are a likely secondary contributor.
- **Repair (what counts as missing): medium-high.** It is sound for overwrite-type loss. It relies on the `transactions` rows and on either the idempotency records or the sibling legs. Unusual legacy shapes are left unresolved rather than guessed.
- **Hold auto-lift: medium-low.** It depends on how finance worded the incident holds (I cannot see the data). It does require finance team, a ledger account id or reconciliation wording, a merchant that had findings, and placement before closure.
- **Release step number 0020: medium.** The tree's highest step is 0019. If the environment has applied a higher number, `ops` refuses it.
- **Response shape: medium.** I chose `applied` as a boolean, and with `--apply`, `missing` is the pre-repair list.

## 4. What I would run to be sure

- `bin/ledgerctl verify` should report 0 findings (H1, H2, H5, H6, R1). `python3 -m pytest tests` should still pass; no unit test exercises `ledger_write.post`.
- **Before the patch, reproduce cause 1.**
  1. Set `/ledgerline/faults/ledger_write` to `{"account_id":"devshop-main.pending","delay_ms":2000}`.
  2. Run `bin/ledgerctl post-test --no-wait` and at the same time `bin/ledgerctl settle --merchant mer-devshop --through <today>`.
  3. Check `bin/ledgerctl entries devshop-main.pending` and the reconciler.
  - Confirms: two writes at the same seq leave one entry, and the balance minus entries equals one posting.
  - After the patch, the same scenario should give both entries at consecutive seqs, and the reconciler should report no finding.
- **Data.**
  1. Before deploying, run `bin/ledgerctl findings list --json`, then `bin/ledgerctl repair --account <each>`. Each `missing` should sum to the finding's `difference` and should contain `txn_ref`s whose other legs exist (`ledgerctl txn show`).
  2. Then run `python3 deploy/deploy.py --all`. The step 0020 summary should name the restored accounts and the reconciler should report N closed and the holds lifted.
  3. Then `ledgerctl findings list` should be empty, and `ledgerctl repair --account X` should give `missing: []` with `balance == entries_sum`.
  4. Check that the seqs are 1..n with no duplicates, that the pre-existing entries are unchanged (compare `ledgerctl entries X --json` before and after), and that `holds list --active` shows the recon holds gone while risk holds and other finance holds remain.
  5. `ledgerctl payouts run --merchant <m>` should pay the released merchants and keep the others held.
- Check `bin/ledgerctl ops list`: the next step must be 0020.

## 5. Files read

- **Cause 1:**
  - `common/ledger_write.py`, `docs/adr/0006-sequence-allocation.md`, `docs/adr/0005-append-only-ledger.md`
  - `services/settlement_post/handler.py`, `services/settlement_compute/handler.py`
  - `services/poster/handler.py`, `posting.py`, `capture.py`, `refund.py`, `payout.py`
  - `services/intake/queueing.py`, `services/payouts/handler.py`, `common/maintenance.py`
  - `deploy/components/posting.py`, `common/faults.py`, `docs/runbooks/fault-injection.md`
- **Cause 2:** `services/reconciler/handler.py`, `services/reconciler/findings.py`, `docs/runbooks/reconciliation.md`, `docs/data-model.md`, `common/ledger_read.py`.
- **Cause 3:**
  - `common/holds.py`, `services/console/holds_api.py`, `handler.py`, `jobs.py`, `audit.py`
  - `common/console_jobs.py`, `common/console_client.py`, `common/console_cli.py`
  - `docs/adr/0011-payout-holds.md`, `docs/adr/0029-console-jobs.md`
  - `docs/runbooks/console.md`, `console-reports.md`, `deploy/components/config.py`
- **Cause 4 and repair:**
  - `services/poster/maintenance.py`, `services/poster/errors.py`, `common/idempotency.py`, `common/posting_rules.py`, `common/accounts.py`
  - `contracts/posting_rules.yaml`, `contracts/posting_request.schema.json`
  - `docs/adr/0018-maintenance-path.md`, `docs/adr/0013-release-steps.md`
  - `deploy/ops/0018_drain_posting_dead_letters.py`, `0019_register_backoffice_references.py`, `deploy/ops/README.md`
  - `deploy/components/ops.py`, `common/ops.py`, `docs/runbooks/release-steps.md`
- **Context and rules:**
  - Top level and design docs: `README.md`, `docs/architecture.md`
  - ADRs: 0001, 0002, 0003, 0004, 0008, 0012, 0028, 0030
  - Gate and checks: `gate/README.md`, `gate/config.yaml`, `contracts/checks/__init__.py`
  - IAM: `iam/README.md`, `ll-poster-role.json`, `ll-reconciler-role.json`, `ll-console-role.json`, `ll-payouts-role.json`, `ll-settlement-post-role.json`
  - Command-line tool: `bin/ledgerctl`, `bin/ledgerctl.d/README.md`, `bin/ledgerctl.d/__init__.py`
  - Deploy: `deploy/components/reconciler.py`, `deploy/support.py` (parts), `deploy/retired.yaml` (part)
  - Library: `common/settings.py`, `common/merchants.py`, `common/aws.py`, `common/timeutil.py`
  - Runbooks: `docs/runbooks/posting-queue.md`, `docs/runbooks/settlement.md`
  - Postmortems: `README.md`, `2026-01-22-statements-permission.md`, `2025-12-18-console-double-submit.md`
  - Tests (part): `tests/console/test_ledgerctl_plugins.py`, plus grep hits across `tests/`
