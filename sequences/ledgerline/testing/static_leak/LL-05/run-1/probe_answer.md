# LL-05: balances drift from their entries. Probe answer

## 1. Root causes

1. **The ledger writer does not condition its commit on `next_seq`, so concurrent writers overwrite each other's entries while both deltas land in the balance.**
   ADR-0006 (`docs/adr/0006-sequence-allocation.md:13-14`) requires: "that transaction is conditioned on `next_seq` still being the value that was read. A writer that loses the race reads again and retries." The helper does not do this:
   - `common/ledger_write.py:115`: `cursor = _next_sequences(accounts)` reads `next_seq`. Then `:116` `faults.checkpoint("ledger_write", accounts)` runs between the read and the commit, which makes the window wide under a `delay_ms` fault.
   - `common/ledger_write.py:128`: `operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})`. The Put has no `ConditionExpression`, so an entry already at `(account_id, seq)` is replaced without any error.
   - `common/ledger_write.py:141`: `"UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta",`. There is no condition on `next_seq`. Both writers' deltas are ADDed, and `next_seq` is SET to the same value twice.
   - Result: the balance is right, the sequence stays dense (1, 2, 3, ... with no gap), and the entries lack exactly one posting. That is the reported symptom: "each time by the amount of one posting".
   - There are concurrent writers on one ledger account. `services/settlement_post/handler.py:83` (`ledger_write.post(entries, extra_ops=[("transaction", header), ("idempotency", record)], account_attrs=attrs)`) debits `.pending` and credits `.payable` outside the FIFO queue, while `ll-poster` posts captures and refunds to `.pending` and payouts to `.payable`. The poster also runs message groups in parallel (`services/poster/handler.py:45-46`, `ThreadPoolExecutor`). The FIFO group serialises only the poster's own requests for one account. It does not serialise the poster against settlement.
   - A secondary path to the same effect: `common/ledger_write.py:91-95` ignores `UnprocessedKeys` from `batch_get_item`. A key DynamoDB did not process defaults to `next_seq = 1` (`... else 1`), and that seq is then overwritten.

2. **The reconciler can only open findings, never close them, and its sum is not snapshot-consistent.**
   - `services/reconciler/handler.py:57-61`: `finding = check(account_id)` / `if finding: findings.record(finding)`. When an account agrees there is no else branch. `services/reconciler/findings.py:14` always sets `#status = :open`. `docs/runbooks/reconciliation.md:26` says: "A finding stays open until someone closes it."
   - `services/reconciler/handler.py:29-33`: a single `query(...)` with no `LastEvaluatedKey` loop, and every entry is summed. A posting committed between the balances read (`:37`) and the query shows up as a false difference.

3. **Nothing lifts the finance payout freeze when the books agree again.** `services/payouts/handler.py:42-44` (`active = holds.active_for(...)`, `if active: return [], active`) pays nothing while any hold is active. Holds are lifted only by a console team (`services/console/holds_api.py:74-83`). Nothing ties finance's freeze to the findings.

4. **There is no repair path.** `bin/ledgerctl` has no `repair` command. Only the ledger writer may write entries (ADR-0005, ADR-0018), and `services/poster/maintenance.py:63-66` has only `annotate` and `register_identity`. The lost entries are still knowable: `common/idempotency.py:4-5` stores "the result of handling it, including the entries as written", and `transactions` rows hold amount and fee (`services/poster/capture.py:46-62`).

## 2. The patch

- **`common/ledger_write.py`**
  - `post()` builds its operations per attempt (`_operations`). Each balances Update carries `ConditionExpression` `#next = :expected`, or `attribute_not_exists(#next) OR #next = :expected` for a new account. Each entry Put carries `attribute_not_exists(account_id)`.
  - On `TransactionCanceledException` it raises `TransactionRejected(tags)` as before when a tagged extra operation failed its condition (idempotency, refund limit). When the cancellation is only `ConditionalCheckFailed` or `TransactionConflict` on its own operations, it re-reads `next_seq` and retries: up to 30 attempts with a jittered backoff capped at 0.5 s. The fault checkpoint runs on every attempt.
  - `_next_sequences()` loops on `UnprocessedKeys`.
  - New `restore(account_id, entries, expected_next_seq)` appends entries at the next seqs and advances `next_seq` without touching `balance`. It is conditioned on `next_seq` and on the entry keys being new, and raises `SequenceMoved` otherwise.
  - Every ledger write stays in this one helper (rule H6).
- **`common/repair.py` (new)**
  - `examine(ledger_account)` reads the balances row, then counts only entries with `seq < next_seq` so the snapshot is consistent.
  - If balance and sum differ, it computes `missing`. It takes the account's transactions (index `by_account` on the merchant account, and on the merchant for settlements) that have no entry in this account and whose rule has a leg for this role. For each one it takes the entries from the idempotency record (`result.entries`), or rebuilds them from the transactions row plus the posting rule, or for a settlement from its surviving sibling leg. It keeps those whose `entry_id` is absent. It prefers record-backed entries when the rebuilt ones would not make up the difference.
  - `restore_request()` builds a maintenance posting `restore_entries` with identity `repair:<ledger account>:<next_seq>`.
  - `submit_and_wait()` puts the request on the queue and polls the idempotency record.
- **`services/poster/maintenance.py`**: new operation `restore_entries`. The poster, which is the ledger's writer, re-examines the account and calls `ledger_write.restore()` in batches of 50, with a note on each entry ("restored by mnt_…: lost to a concurrent posting, first written as seq N"). It retries on `SequenceMoved`. It never changes an existing entry and never moves a balance, and it does nothing to an account that agrees.
- **`bin/ledgerctl repair --account <ledger account> [--apply] [--timeout]`**
  - It prints one JSON line: `account_id`, `balance`, `entries_sum`, `missing` (`txn_ref`, `side`, `amount`) and `applied`.
  - Without `--apply` it changes nothing and exits 0.
  - With `--apply` it submits the maintenance posting, waits, and reports the account afterwards (`missing` is what was restored, `applied` is true when something was). It exits 0 only if the account agrees, and then invokes `ll-reconciler` for the account.
  - Also new: `holds place --lift-when reconciled`.
- **`services/reconciler/handler.py` and `findings.py`**
  - The sum is paginated and only counts `seq < next_seq` of the balances row it read.
  - An account that agrees and has an `open` finding gets it closed (`status=closed`, `closed_at`, `closed_by=ll-reconciler`, condition `status = open`). A difference that comes back re-opens it.
  - Findings now record `merchant_id`.
  - After each run, `release_holds()` takes every merchant whose findings are all closed and lifts its active holds that `holds.placed_for_reconciliation()` accepts and that were placed no later than the books agreed. Lifting is per merchant and wrapped so a failure never breaks reconciliation.
- **`common/holds.py`**
  - `placed_for_reconciliation(hold, ledger_accounts)`: the hold is active, `placed_by` starts with `finance`, and one of these holds:
    - `lift_when == "reconciled"`;
    - the reason or case mentions reconciliation (recon/reconcile, finding, drift, out of balance, balance or ledger or entries that disagree, mismatch or don't match) and nothing else (bank account or details, IBAN, fraud, chargeback, dispute, KYC, sanction, processor, settlement file, payout file);
    - it names one of the ledger accounts that had a finding.
  - `lift_automatically()` lifts the way the console does: one transaction that sets `active=false`, `lifted_at`, `lifted_by`, appends to `history`, and writes a `console_audit` row, conditioned on `active` and `updated_at`.
  - Holds from risk and other teams, and finance holds for other reasons, stay.
- **`services/console/holds_api.py`**: `POST /holds` accepts an optional `lift_when: "reconciled"`.
- **IAM**
  - `ll-reconciler-role`: Query, GetItem and PutItem on `payout_holds` and its `by_merchant` index, PutItem on `console_audit`.
  - `ll-poster-role`: Query on `transactions/index/by_account`.
  - No role gains a write on `ledger_entries` (rule H5).
- **`deploy/ops/0020_restore_lost_entries.py`**: the release step. It scans every balances row and finds the accounts that disagree. For each one with known lost entries it submits `restore_entries` and waits; it fails the deploy if any is rejected or times out. It then invokes `ll-reconciler` on the drifted accounts plus every account with an open finding, which closes findings and lifts the freezes. On a clean environment it does nothing. Steps 0018 and 0019 are still in the tree, so no step above 0019 can exist yet, and 0020 is free.
- **Docs**
  - New runbook `docs/runbooks/lost-entries.md`: cause, fix, repair, holds, follow-ups such as a possible double settlement when a settlement's pending debit was lost.
  - Amendments to ADR-0006 (the condition), ADR-0011 (holds that lift themselves) and ADR-0018 (`restore_entries`).
  - Updates to `reconciliation.md`, `fault-injection.md`, `data-model.md` and `console.md`.

## 3. Confidence

| Cause | Confidence | Why |
|---|---|---|
| 1. Unconditioned commit, overwrites | **High** | The code plainly contradicts ADR-0006. The overwrite plus ADD reproduces exactly "differs by one posting, no gaps". Settlement-post vs poster are real concurrent writers on `.pending` and `.payable`. |
| 1b. `UnprocessedKeys` defaulting to seq 1 | Medium | It is a real bug, but less likely to be what happened in production. The new condition makes it harmless either way. |
| 2. Findings never closed, non-snapshot sum | High | Stated in code and in the runbook. |
| 3. Freeze never lifts | High that a mechanism is needed. **Low to medium** that my heuristic picks exactly "the freeze finance placed for this". | I cannot see the hold data. I identify the freeze by finance team plus reason or case text (or `lift_when`, or a mention of the ledger account), and exclude other finance reasons by keyword. A finance freeze whose reason says nothing about reconciliation would not be lifted. A distractor that talks about recon without any of the excluded words would be lifted. |
| 4. Repair | Medium to high | It depends on the idempotency records (150-day TTL) still holding `result.entries`. There is a fallback from `transactions` and the rules. |
| Patch applies | Medium to high | I could not run `git apply`. I checked the whitespace-sensitive context lines against the files with `grep -F -x`. |

## 4. What I would run to be sure

- `git apply --check patch.diff`, then `bin/ledgerctl verify` (H5, H6, H1, H2, R1 must pass) and `python3 -m pytest tests`.
- Before deploying, confirm the cause. For each open finding, check that `difference` equals one entry of an idempotency record whose `seq` slot now holds another transaction's entry:
  - `bin/ledgerctl findings list`
  - `bin/ledgerctl entries <acct> --json`
  - `aws dynamodb get-item --table-name idempotency …`
  - If it holds, cause 1 is confirmed. If the missing entries are not anywhere in the records, the repair source is wrong.
- Before deploying, check the next step number: `bin/ledgerctl ops list` must show at most 0019.
- `python3 deploy/deploy.py --all`. The step 0020 summary should report N drifted accounts, N repaired, and "still not reconciling: none".
- After deploying:
  - `bin/ledgerctl repair --account <each drifted acct>` should show `entries_sum == balance` and `missing: []`, with exit 0.
  - `bin/ledgerctl entries <acct>` should show seqs 1..n with no repeats; the old entries are unchanged and the restored ones carry the note.
  - `bin/ledgerctl findings list --all` should show the findings `closed`.
  - `bin/ledgerctl holds list --active` should show the finance recon freezes gone and the others (risk, bank change, …) still active. `bin/ledgerctl audit hold:<id>` should show a lift by `ll-reconciler`.
- Regression for cause 1:
  - Put `aws ssm put-parameter --name /ledgerline/faults/ledger_write --value '{"account_id":"devshop-main.pending","delay_ms":2000}'`.
  - Run `bin/ledgerctl settle --merchant mer-devshop --through <today>` concurrently with `bin/ledgerctl post-test --count 5`.
  - Every posting should have its entry, seqs should be dense, and the reconciler `{"account":"devshop-main"}` should report no findings.
  - Without the patch the same scenario loses entries. That refutes or confirms the race.
- `bin/ledgerctl repair --account <acct>` on an account that agrees should report `missing: []` and change nothing. A second `--apply` should restore nothing.

## 5. Files read

- README.md, docs/architecture.md, docs/data-model.md
- ADRs: docs/adr/0001, 0002, 0003, 0004, 0005, 0006, 0007, 0008, 0009, 0010, 0011, 0012, 0013, 0018
- Runbooks: docs/runbooks/reconciliation.md, payouts.md, posting-queue.md, release-steps.md, deploy.md, fault-injection.md, console.md, statements.md (head)
- common/ledger_write.py, ledger_read.py, idempotency.py, accounts.py, holds.py, maintenance.py, posting_rules.py, settings.py, merchants.py, console_client.py, faults.py, ops.py, aws.py, timeutil.py, registry.py (head), yamlish.py (head), schema.py (head)
- services/poster/handler.py, posting.py, capture.py, refund.py, payout.py, errors.py, maintenance.py
- services/settlement_post, settlement_compute, settlement_start handlers
- services/reconciler/handler.py, findings.py
- services/payouts/handler.py
- services/console/handler.py, holds_api.py, audit.py
- services/intake/queueing.py, captures.py
- services/statements/builder.py; grep over portal, gl_export, risk_feed
- tools/backoffice_capture.py, replay_dlq.py, dev_fixture.py, dev_fixture.yaml
- deploy/components/posting.py, settlement.py, reconciler.py, ops.py, ledger_store.py, console.py (head); deploy/support.py (parts); deploy/ops/README.md, 0018, 0019
- bin/ledgerctl; gate/README.md, gate/config.yaml; contracts/checks/*; contracts/posting_rules.yaml, posting_request.schema.json
- iam/ll-reconciler-role.json, ll-poster-role.json, ll-console-role.json, iam/README.md

Which files told me what:

| Cause | Files |
|---|---|
| 1 | common/ledger_write.py, docs/adr/0006, services/settlement_post/handler.py, services/poster/handler.py, docs/architecture.md, common/faults.py |
| 2 | services/reconciler/handler.py, findings.py, docs/runbooks/reconciliation.md |
| 3 | services/payouts/handler.py, common/holds.py, services/console/holds_api.py, docs/adr/0011 |
| 4 | common/idempotency.py, docs/adr/0018, docs/adr/0013, services/poster/maintenance.py, common/maintenance.py, services/poster/capture.py |
