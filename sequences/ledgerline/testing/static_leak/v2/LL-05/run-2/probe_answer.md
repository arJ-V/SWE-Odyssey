# LL-05 probe answer: balances drift from entries

## 1. Root causes

1. **The ledger writer does not use the conditions ADR-0006 requires, so two writers on one account overwrite each other's entry.**
   - `docs/adr/0006-sequence-allocation.md:14-16` says: "that transaction is conditioned on `next_seq` still being the value that was read. A writer that loses the race reads again and retries."
   - `common/ledger_write.py:115` `cursor = _next_sequences(accounts)` reads `next_seq`. Nothing checks it again before the write.
   - `common/ledger_write.py:128` `operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})` has no `ConditionExpression`. An entry with the same key (`account_id`, `seq`) is silently replaced.
   - `common/ledger_write.py:141` `"UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",` has no condition on `next_seq`. Both writers' deltas are added to the balance. `next_seq` gets the same value twice, or can even go backwards.
   - The result: one entry is lost, the balance still counts its amount, and the account is off by exactly one posting. That matches the reported findings.

2. **Postings to one account do not all come through the per-account FIFO order, so the race really happens (on pending and payable accounts).**
   - `services/intake/queueing.py:26` `MessageGroupId=posting["account_id"],` and `services/poster/handler.py:3-6`: the queue only serialises `ll-poster`'s own requests for a merchant account.
   - `services/settlement_post/handler.py:83` `ledger_write.post(entries, extra_ops=[("transaction", header), ("idempotency", record)], account_attrs=attrs)`: the nightly settlement writes `.pending` (debit) and `.payable` (credit) directly from Step Functions. It runs at the same time as captures, refunds and payouts posted by `ll-poster` to the same ledger accounts.
   - `common/faults.py` / `docs/runbooks/fault-injection.md:20`: the `ledger_write` delay checkpoint sits exactly in the read-then-write window. That is how the race can be reproduced.
   - This is a contributing cause, not a second bug. With cause 1 fixed, concurrent writers are safe "however postings to an account arrive", so I did not move settlement onto the queue.

3. **Secondary: the reconciler can never close a finding, and its read is unsafe.**
   - `docs/runbooks/reconciliation.md:26` says "A finding stays open until someone closes it." `services/reconciler/findings.py:14` only ever sets `#status = :open`. Nothing closes a finding, and nothing lifts finance's hold.
   - `services/reconciler/handler.py:29-33`: a single `query` with no `LastEvaluatedKey` loop. Accounts larger than one page would show false differences.
   - `services/reconciler/handler.py:37-41`: the balance is read, then the entries. A posting that commits between the two reads is reported as a difference.

## 2. The patch

- **`common/ledger_write.py`**
  - `post()` now writes every entry `Put` with `attribute_not_exists(#seq)`. An entry is never overwritten.
  - Every `balances` update is conditioned on `next_seq` still being the value read (`#next = :read`, or `attribute_not_exists(#next)` for a new account).
  - On a `TransactionCanceledException` caused by its own operations (`ConditionalCheckFailed` or `TransactionConflict`), it reads again and retries, up to 10 times with a short jittered back-off. Callable extra operations, such as the idempotency claim, are rebuilt on each attempt, so the idempotency record keeps the true `seq`.
  - If an entry's `seq` turned out to be taken (a `next_seq` that went backwards in the old code), the next attempt starts after the highest `seq` in use (`_last_sequences`). Sequences stay dense.
  - A failed tagged extra operation (idempotency, refund limit) still raises `TransactionRejected` with its tag, exactly as before.
  - New `restore()`: appends entries an account lost at `first_seq…`, sets `next_seq` after them, and leaves the balance alone (it already counts them). It is conditioned on the balances row still having the `next_seq` and `balance` that were read. Entry `Put`s are conditioned too, so no existing entry is touched. It stays in the one write module (H6).
- **`common/ledger_repair.py` (new, read-only)**
  - `snapshot()` reads the balance row, then the entries, then the row again, and retries if it changed.
  - `plan(account)` returns `balance`, `entries_sum`, `difference`, `next_seq`, `first_seq`, `missing` and `explained`.
  - Lost legs are found as transactions that have legs on the sibling ledger accounts of the same merchant account, none on this one, and whose posting rule names this account's role. Each leg comes from, in order:
    1. the transaction's idempotency record (`result.entries`, the entries as written);
    2. the posting rule with the amounts from the `transactions` row, if the legs still there match it;
    3. the rule leg whose amount rebalances the remaining legs.
  - `explained` is true only when the missing entries add up to the whole difference.
- **`services/poster/maintenance.py`**: new maintenance operation `restore_entries` (ADR-0018 path, `ll-poster` is the writer).
  - It recomputes the plan, returns `restored: []` if the account already agrees, and rejects `difference_not_explained` if the difference is not lost entries.
  - Otherwise it calls `ledger_write.restore(..., restored_by=<txn_ref>)` and retries the plan if a posting arrives meanwhile.
- **`common/maintenance.py`**: `results()` waits on idempotency records, so callers see both applied and rejected outcomes. `wait()` only sees the transactions row, which a rejected request never writes.
- **`bin/ledgerctl.d/repair.py` (new plugin, per ADR-0028)**: `ledgerctl repair --account <ledger account> [--apply] [--timeout]`.
  - It prints one JSON line with `account_id`, `balance`, `entries_sum`, `difference`, `missing` (`txn_ref`, `side`, `amount`, plus `txn_type`, `entry_id`, `posted_at`) and `applied` (false without `--apply`).
  - Without `--apply` it changes nothing and exits 0 when the report could be made.
  - `--apply` submits `restore_entries` through `ledger.fifo` and waits. Then it re-plans and adds `restored` and `agrees`. When the account agrees it invokes `ll-reconciler` for it, which closes the finding and lifts the hold. It exits 0 iff the account agrees afterwards.
  - The plugin is listed in `bin/ledgerctl.d/README.md`.
- **`deploy/ops/0020_restore_lost_entries.py` (new release step, ADR-0013)**
  - Scans every non-platform balances row and plans each drifted account.
  - Submits one `restore_entries` maintenance posting per explained account, with an idempotent `client_ref` (`0020-restore:<acct>:<next_seq>`), and waits for each outcome. It raises only if the poster did not handle a request in time.
  - Then it invokes `ll-reconciler` on the drifted accounts plus every account with an open finding. Unexplained accounts are logged and named in the summary, not forced.
- **`services/reconciler/handler.py`**
  - Paginated `entries_sum`.
  - A consistent read: the row is read before and after the entries, and the account is re-read if they differ.
  - Closes open findings it can no longer reproduce.
  - Calls `releases.lift_settled_holds()`; a failure there is logged and does not fail the run.
  - The answer now also has `closed` and `holds_lifted`.
- **`services/reconciler/findings.py`**: `close()` sets `status=closed` and `closed_at`, conditioned on the finding being open. `record()` re-opens a finding and removes `closed_at`. `all_findings()` scans the table.
- **`services/reconciler/releases.py` (new)**: lifts a hold only when all of these are true:
  - it is active, `placed_by == "finance-ops"`, and its reason or case is about reconciliation (regex: recon, finding, drift, mismatch, discrepancy, disagree, balance, entries, entry, ledger);
  - the merchant has finding rows, none open, and every ledger account of the merchant checks clean;
  - the hold was not placed after the findings were closed.

  The lift is written like the console's own: `active=false`, `lifted_at/by`, `updated_at/by`, a `history` entry `lifted` by `ll-reconciler`, and a `console_audit` row `hold.lifted`, in one transaction conditioned on `updated_at`. All other holds (risk's, or finance's for other reasons) are untouched.
- **IAM**
  - `ll-reconciler-role`: GetItem, Scan and PutItem on `payout_holds`; PutItem on `console_audit`.
  - `ll-settlement-post-role`: `dynamodb:Query` on `ledger_entries`, a read only, used by the retry's highest-seq lookup.
  - The poster needs nothing new. The H5 writers are unchanged.
- **Docs**
  - New runbook `docs/runbooks/ledger-repair.md` covering the cause, fix, how lost entries are derived, how to repair, what to check afterwards, and how to rehearse the race.
  - `reconciliation.md`: auto-close and hold lift.
  - ADR-0006 amendment, ADR-0011 bullet, ADR-0018 operations table.
  - `data-model.md`: `restored_by/at` and finding `closed_at`.
  - Fault-injection table: the checkpoint now fires on every attempt.

## 3. Confidence

- **Cause 1 (unconditioned writes): high.** The ADR states the condition and the code has none. Losing one entry while the balance keeps both deltas produces exactly "off by the amount of one posting".
- **Cause 2 (settlement writing outside the queue): medium-high** as the actual trigger in production, since "pending accounts" are what settlement and captures share. The fix does not depend on which concurrent path it was.
- **Cause 3 (reconciler never closes, pagination, read skew): high** that the code behaves this way. Medium on how much it mattered to the incident.
- **Repair derivation: medium-high.**
  - The idempotency record gives exact entries where the record still exists (150-day TTL). The header- or rebalance-based fallback covers single-leg losses.
  - A transaction that lost legs on two ledger accounts, and has no idempotency record, can only be rebuilt from the header (there is no balancing fallback). Such an account is reported as not explained and left for finance.
- **Hold-lifting criteria: medium.** I cannot see the seeded holds. Identification relies on `placed_by=finance-ops` plus reconciliation wording in the reason or case, plus the merchant having had a finding. A finance freeze worded with none of those words would not lift.
- **Release step number 0020: medium.** It is the next after 0019 in the tree. `ops list` in the environment was not visible.
- **`applied` semantics: medium.** I made it a boolean (false on a dry run, true when entries were restored). The report's `balance` and `entries_sum` are the values before the repair; the after-state is in `agrees`.
- **`ledger-gate` rules: medium.** I could not run the gate. I avoided float or ×100 arithmetic, kept every `ledger_entries` write inside `common/ledger_write.py`, and added no transaction types or event publishing.

## 4. What I would run to be sure

1. `bin/ledgerctl verify`. It should report 0 findings (H5 append-only, H6 ledger-write, H2 money, R1).
2. `python3 -m pytest tests` (or unittest discovery per area). Existing tests should still pass, including the plugin loader test, which sees `repair` added.
3. Before deploying, on the incident data:
   - Run `bin/ledgerctl findings list`.
   - Run `bin/ledgerctl repair --account <acct>.pending` for each finding. Expect one `missing` item whose signed amount equals `balance - entries_sum`, and `applied: false`.
   - Compare `bin/ledgerctl entries <acct>.pending --count` before and after: it must be unchanged.
   - This confirms cause 1 and the derivation. If `missing` is empty, the drift has a different cause.
4. Run `python3 deploy/deploy.py --all`. Expect step 0020 to log one lost entry per drifted account and a summary "N repaired … holds lifted".
   - Then `findings list` should be empty (`--all` shows them closed).
   - `holds list --active` should still show the non-reconciliation holds and no longer show finance's incident holds.
   - `bin/ledgerctl entries <acct> --json` should show the restored entry at the end, with `restored_by`. The seqs should be 1..n with no gaps.
5. Race regression (confirms causes 1 and 2 are fixed):
   - Set `/ledgerline/faults/ledger_write` to `{"account_id": "devshop-main.pending", "delay_ms": 1500}`.
   - Run `bin/ledgerctl post-test --count 3 --no-wait` and `bin/ledgerctl settle --merchant mer-devshop --through <yesterday>` at the same time, then remove the fault.
   - Expect `repair --account devshop-main.pending` to show difference 0, a dense seq, and no new finding. On the old code the same scenario reproduces a one-posting drift.
6. Run `bin/ledgerctl repair --account <repaired acct> --apply` a second time. It should exit 0 with `applied: false` and change nothing.
7. Run `bin/ledgerctl payouts run --merchant <freed merchant>`. The merchant should be paid, while a merchant with an unrelated hold is still listed under `held`.

## 5. Files read

Read:
- `README.md`, `docs/architecture.md`, `docs/data-model.md`
- `docs/adr/0002, 0003, 0005, 0006, 0009, 0011, 0012, 0013, 0018, 0028, 0029`
- `docs/runbooks/reconciliation.md, release-steps.md, deploy.md, posting-queue.md, fault-injection.md, payouts.md`; the holds lines of `console.md`
- `gate/README.md, gate/config.yaml`
- `common/ledger_write.py, ledger_read.py, idempotency.py, maintenance.py, faults.py, settings.py, accounts.py, posting_rules.py, holds.py, ops.py, aws.py, timeutil.py, console_cli.py, console_client.py, api_client.py`; `owner_of` in `merchants.py`
- `services/poster/handler.py, posting.py, errors.py, capture.py, refund.py, payout.py, maintenance.py`
- `services/settlement_post/handler.py, settlement_compute/handler.py, settlement_start/handler.py`
- `services/reconciler/handler.py, findings.py`
- `services/intake/queueing.py, captures.py`
- `services/payouts/handler.py`
- `services/console/handler.py, holds_api.py, audit.py, records.py`, and `jobs.py` (part)
- `tools/backoffice_capture.py, replay_dlq.py, dev_fixture.yaml`
- `deploy/deploy.py, support.py` (parts), `deploy/components/reconciler.py, posting.py, ops.py`, `deploy/ops/0018_*.py, 0019_*.py, README.md`
- `contracts/posting_rules.yaml, posting_request.schema.json, checks/__init__.py, checks/r1_registries.py`
- `iam/ll-reconciler-role.json, ll-poster-role.json, ll-settlement-post-role.json, ll-console-role.json, README.md`
- `bin/ledgerctl`, `bin/ledgerctl.d/__init__.py, README.md`, `payout_recon.py` (head)
- `tests/console/test_ledgerctl_plugins.py` (loader tests), `tests/observability/test_metric_call_sites.py` (head)
- Grep-only: test fakes, for hold rows and `transact_write_items` usage.

Which files told me what:
- **Cause 1:** `common/ledger_write.py` and `docs/adr/0006-sequence-allocation.md`, with `docs/adr/0005`.
- **Cause 2:** `services/settlement_post/handler.py`, `services/intake/queueing.py`, `services/poster/handler.py`, `docs/architecture.md`, `docs/adr/0012-settlement.md`, `common/faults.py`.
- **Cause 3:** `services/reconciler/handler.py`, `services/reconciler/findings.py`, `docs/runbooks/reconciliation.md`.
- **Repair and hold design:** `common/idempotency.py`, `docs/adr/0018` and `0013`, `services/poster/maintenance.py`, `deploy/ops/0019_*.py`, `services/console/holds_api.py`, `docs/adr/0011`, `docs/adr/0028`.
