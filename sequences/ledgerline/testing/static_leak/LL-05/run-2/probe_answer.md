# LL-05 "balances drift from entries": probe answer

## 1. Root causes

1. **The ledger writer does not guard its sequence allocation, so two concurrent postings to one
   ledger account take the same `seq`. The second entry overwrites the first, and the balance still
   gets both amounts.**
   - `common/ledger_write.py:115` `cursor = _next_sequences(accounts)` reads `next_seq` outside the
     transaction (a plain `batch_get_item`, lines 90-96).
   - `common/ledger_write.py:128` `operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})`
     is an unconditional Put. A second writer with the same `(account_id, seq)` silently replaces
     the entry.
   - `common/ledger_write.py:141` `"UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",`.
     The balances Update has no `ConditionExpression`, so both writers commit. Both ADD their delta
     and both set `next_seq` to N+1, which leaves no gap in the sequence and makes the loss
     invisible to anything except the reconciler.
   - This breaks the documented rule `docs/adr/0006-sequence-allocation.md`: "that transaction is
     conditioned on `next_seq` still being the value that was read. A writer that loses the race
     reads again and retries."
   - Who races: `ll-poster` serialises one merchant account through the FIFO group
     (`services/intake/queueing.py:26` `MessageGroupId=posting["account_id"]`). But
     `ll-settlement-post` writes the same pending and payable accounts directly, outside the queue:
     `services/settlement_post/handler.py:83`
     `ledger_write.post(entries, extra_ops=[("transaction", header), ("idempotency", record)], account_attrs=attrs)`.
     A capture or refund posted to `<acct>.pending` while that merchant's settlement is posted can
     lose its entry, or the settlement's. That matches the symptom: findings on pending accounts,
     each off by one posting. The fault checkpoint between the read and the write
     (`common/ledger_write.py:116` `faults.checkpoint("ledger_write", accounts)`, which accepts
     `delay_ms`) widens the same window.

2. **Nothing closes a finding or ends the freeze.** This is missing behaviour that the request asks
   for, not a defect in the drift itself.
   - `services/reconciler/findings.py:14` only ever sets `#status = :open`, and the handler
     (`services/reconciler/handler.py:57-62`) never revisits rows. `docs/runbooks/reconciliation.md:26`
     says "A finding stays open until someone closes it."
   - Payouts skip any merchant with an active hold (`services/payouts/handler.py:42-44`
     `active = holds.active_for(...)`, `if active: return [], active`), and only the console lifts
     holds (`services/console/holds_api.py:74-83`).

3. **Minor: reconciler reads that can mis-report** (they contribute nothing to the real drift).
   - `services/reconciler/handler.py:29-33` reads only one page of the entries query (no
     `LastEvaluatedKey` loop), so a large account can show a false difference.
   - `services/reconciler/handler.py:37-41` reads the balance and the entries non-atomically, so a
     posting in flight can show as a transient finding. Once findings close automatically and
     freezes depend on them, both matter.

## 2. The patch

- **`common/ledger_write.py`**
  - Every entry Put now carries `ConditionExpression: attribute_not_exists(account_id)`.
  - Every balances Update now carries `#next = :seen`, or `attribute_not_exists(#next) OR #next = :seen`
    when the account is new.
  - The send goes through `_transact()`. When one of the writer's own conditions fails, or a
    `TransactionConflict` occurs, it raises the new `SequenceConflict`. A failed condition on a
    caller's tagged extra op still raises `TransactionRejected(tag)`, so the idempotency, refund
    guard and settlement callers behave exactly as before.
  - `post()` re-reads and retries on `SequenceConflict`, up to `MAX_ATTEMPTS` (30) with jittered
    backoff, and rebuilds the callable extra ops each attempt.
  - New `restore(ledger_account, entries, balance=, next_seq=)` appends lost entries under the next
    sequence numbers. It leaves the balance unchanged, is conditioned on the balance and `next_seq`
    being what the caller read, and never touches an existing entry.
- **`common/ledger_repair.py`** (new, read-only).
  - `snapshot()` reads a balance and its entries consistently.
  - `inspect(ledger_account)` returns `balance`, `entries_sum`, `missing` [{txn_ref, side, amount}],
    the complete entries to restore, and `explained` (whether restoring them makes the account
    agree).
  - Expected legs per posted transaction of the merchant account (plus the merchant's settlements)
    are worked out in this order:
    1. The posting rule applied to the `transactions` row (amount and fee, or the settlement net
       taken from its sibling leg). This is cross-checked against the legs the other family
       accounts actually hold.
    2. When that does not match, the request's idempotency record (`result.entries` as written,
       which also carries `payer_ref` and the original seq).
  - It never guesses when the account holds unexpected legs for a transaction. An account that
    already agrees reports nothing missing.
- **`services/poster/maintenance.py`**: new maintenance operation `restore_entries`, applied by the
  ledger's writer (ADR-0018).
  - It re-runs `inspect` itself and restores only a set that explains the whole difference;
    otherwise it rejects with `difference_not_explained`.
  - It adds a `note` naming the maintenance txn and the lost seq, and retries on `SequenceConflict`.
- **`bin/ledgerctl repair --account <ledger account> [--apply] [--timeout]`**: prints one JSON line
  with `account_id`, `balance`, `entries_sum`, `missing` and `applied`.
  - Without `--apply` it only reads and exits 0.
  - With `--apply` it submits a `restore_entries` maintenance posting (unique client_ref), waits for
    the idempotency record, and reports balance and entries_sum after the repair.
  - It then invokes `ll-reconciler {"account": ...}` (best effort) so findings close and freezes
    lift at once. It exits 0 only when the account agrees.
- **`deploy/ops/0020_restore_lost_entries.py`**: release step that runs as part of the deploy.
  - Finds every drifted non-platform account, submits `restore_entries` for those whose drift is
    explained, and waits for them.
  - Fails the deploy if the poster refused a restore (the step is then not recorded and can be
    re-run). Unexplained drift is logged and left alone.
  - Finally invokes `ll-reconciler {}`.
- **`services/reconciler/handler.py`**
  - `entries_sum` pages through the whole query and returns the highest seq.
  - `check` re-reads when an entry at or beyond `next_seq` shows a posting in flight.
  - After a run it closes the open findings of the accounts that now agree, then calls
    `freezes.release`. The response adds `closed` and `lifted`.
- **`services/reconciler/findings.py`**: `close()` sets the status to closed, with `closed_at` and
  `closed_by=ll-reconciler`, conditioned on the status still being open. `all_findings()` is new,
  and `record()` removes `closed_*` when a finding reopens.
- **`services/reconciler/freezes.py`** (new): lifts an active hold only when all of these are true:
  - it was `placed_by` a finance team;
  - its reason or case is about reconciliation, findings, drift, or balance versus entries (and not
    about the processor), or it shares a case with such a finance hold;
  - its merchant has or had a finding;
  - every ledger account of every merchant account of that merchant checks clean.

  Risk holds and finance holds for other reasons are never touched.
- **`common/holds.py`**: `lift(hold, actor, note)`. It sets the hold inactive, records `lifted_at`
  and `lifted_by`, appends to the history, and writes the console_audit row `hold.lifted`, all in
  one transaction conditioned on `updated_at` and `active`.
- **IAM**
  - `iam/ll-poster-role.json`: adds `dynamodb:Query` on `transactions/index/by_account`, which
    `restore_entries` needs.
  - `iam/ll-reconciler-role.json`: adds Scan, GetItem and PutItem on `payout_holds`, PutItem on
    `console_audit` and GetItem on `merchants`.
  - No ledger_entries permission changes, so H5 is unaffected.
- **Docs**
  - New runbook `docs/runbooks/ledger-drift.md` covering the cause, the fix, the repair,
    `ledgerctl repair` and the freezes.
  - `docs/runbooks/reconciliation.md` now describes automatic closing and lifting.
  - `docs/data-model.md` lists the finding statuses and the new fields.

Verify-gate considerations: ledger_entries is still written only inside `common/ledger_write.py`
(H6). No float or ×100 arithmetic is applied to amount-named identifiers (H2). No new transaction
types are introduced; `restore_entries` is a maintenance *operation* (H1). No events, registries or
IAM grants on ledger_entries change (H4, R1, H5).

Note on the diff format: blank context lines are written as empty lines rather than a single
space. `git apply` and GNU `patch` both accept that form.

## 3. Confidence

- **Cause 1 (unconditioned writes plus a second, out-of-queue writer): high.** The code plainly
  violates ADR-0006. Every symptom follows: the difference is exactly one posting, it shows on
  pending accounts (where poster and settlement meet), and the sequence has no gap because both
  writers set the same `next_seq`. The fix follows the ADR literally. The retry path needs the
  emulator to return `CancellationReasons`; the existing code already relies on that.
- **Cause 2 (no closing or lifting): high** that it is required. **Medium** on the hold
  identification heuristic: I cannot see the production holds' reason or case text, so a finance
  freeze worded with none of reconciliation, finding, drift, mismatch, disagree, or balance and
  entries would not be lifted. The same is true of a decoy finance hold about bank reconciliation.
- **Cause 3 (reconciler paging and race): medium.** It is real in the code, but probably not what
  produced the reported findings.
- **Repair correctness: medium-high.**
  - It depends on the transactions rows and GSI being present, and on either the sibling legs or the
    idempotency record (retention 150 days by default) being available.
  - Legacy first-release back-office rows (`origin: sync`) can fail to derive; they are skipped
    rather than guessed.
  - Step number 0020 assumes the environment's highest applied step is 0019, as the tree suggests.

## 4. What I would run to be sure

- `bin/ledgerctl verify`: must pass. Watch H1 (my type literals all have rules), H2 and H6.
- `bin/ledgerctl ops list`: confirm 0019 is the highest applied step, so 0020 is accepted.
- Before deploying: `bin/ledgerctl findings list` and, for each finding account,
  `bin/ledgerctl repair --account <acct>`.
  - Expect `missing` to hold one entry whose signed amount equals `balance - entries_sum`.
  - Cross-check with `bin/ledgerctl txn show <txn_ref>`: the txn's other legs exist and the pending
    leg is absent. A settlement and a capture on the same pending account around one seq would
    confirm cause 1.
- `python3 deploy/deploy.py --all`. Expect step 0020's summary to read "N drifted, N restored,
  0 still disagree", with the reconciler closing the findings and lifting the finance freezes.
  - Then `bin/ledgerctl findings list`: nothing open.
  - Then `bin/ledgerctl holds list --active`: only risk holds and holds for other reasons remain.
- Reproduce the race on the fixed code:
  1. Put `/ledgerline/faults/ledger_write` with `{"account_id": "<acct>.pending", "delay_ms": 1500}`.
  2. Run `bin/ledgerctl post-test --account <acct> --no-wait --count 5` while
     `bin/ledgerctl settle --merchant <m> --through <yesterday>` runs. Also invoke two settlements,
     or poster and settlement, concurrently.
  3. Expect `ledgerctl entries <acct>.pending` to show seqs 1..n with no repeats, every txn_ref
     present, and `ll-reconciler` to return no findings.

  On the old code the same scenario reproduces the one-posting drift, which refutes or confirms
  cause 1.
- `bin/ledgerctl repair --account <clean account>` should report `missing: []` and exit 0. `--apply`
  on a repaired account should exit 0 with `applied: false`.
- Check that `ll-poster` and `ll-reconciler` logs show no AccessDenied, which would mean the IAM
  additions are insufficient.

## 5. Files read

Read in full or substantially:
- `README.md`, `docs/architecture.md`, `docs/data-model.md`
- `docs/adr/0001`, `0002`, `0003`, `0004`, `0005`, `0006`, `0008`, `0009`, `0011`, `0012`, `0013`, `0018`
- `docs/runbooks/reconciliation.md`, `fault-injection.md`, `payouts.md`, `console.md`,
  `posting-queue.md`, `deploy.md`, `release-steps.md`, `settlement.md`, `back-office-captures.md`
  (head)
- `common/ledger_write.py`, `ledger_read.py`, `idempotency.py`, `maintenance.py`, `accounts.py`,
  `faults.py`, `posting_rules.py`, `holds.py`, `merchants.py`, `settings.py`, `aws.py`,
  `timeutil.py`, `terms.py`, `registry.py`
- `services/poster/handler.py`, `posting.py`, `capture.py`, `refund.py`, `payout.py`,
  `maintenance.py`, `errors.py`
- `services/intake/handler.py`, `queueing.py`, `captures.py`, `refunds.py`
- `services/settlement_post/handler.py`, `services/settlement_compute/handler.py`,
  `services/settlement_start/handler.py`
- `services/reconciler/handler.py`, `findings.py`
- `services/payouts/handler.py`
- `services/console/handler.py`, `holds_api.py`, `audit.py`
- `tools/backoffice_capture.py`, `tools/replay_dlq.py`, `tools/dev_fixture.yaml` (head)
- `bin/ledgerctl`
- `deploy/deploy.py`, `deploy/support.py` (parts), `deploy/components/posting.py`, `reconciler.py`,
  `ledger_store.py`, `ops.py`, `console.py`, `settlement.py` (head)
- `deploy/ops/0018_drain_posting_dead_letters.py`, `0019_register_backoffice_references.py`,
  `deploy/ops/README.md`, `common/ops.py`
- `gate/README.md`, `gate/config.yaml`, `contracts/checks/__init__.py`, `r1_registries.py`,
  `contracts/posting_rules.yaml`, `contracts/posting_request.schema.json`
- `iam/README.md`, `ll-poster-role.json`, `ll-reconciler-role.json`, `ll-settlement-post-role.json`,
  `ll-payouts-role.json`

Grep only: `services/statements/*`, `services/portal/handler.py`.

Which files told me what:
- Cause 1: `common/ledger_write.py`, `docs/adr/0006-sequence-allocation.md`,
  `services/settlement_post/handler.py`, `services/poster/handler.py`,
  `services/intake/queueing.py`, `common/faults.py`.
- Cause 2: `services/reconciler/findings.py`, `services/reconciler/handler.py`,
  `docs/runbooks/reconciliation.md`, `docs/adr/0011-payout-holds.md`, `common/holds.py`,
  `services/payouts/handler.py`, `services/console/holds_api.py`.
- Cause 3: `services/reconciler/handler.py`.
- Repair design: `common/idempotency.py`, `docs/adr/0018-maintenance-path.md`,
  `docs/adr/0013-release-steps.md`, `services/poster/maintenance.py`, `common/maintenance.py`,
  `iam/*.json`, `gate/config.yaml`.
