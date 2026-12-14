# LL-05: balances drift from entries — probe answer

## 1. Root causes

1. **The ledger writer never applies the condition ADR-0006 requires, so a concurrent writer overwrites an entry.**
   `common/ledger_write.py` reads `next_seq` (`_next_sequences`, lines 90-96), then pauses at a fault checkpoint (line 116), then commits with no condition at all:
   - `common/ledger_write.py:128`: `operations.append({"Put": {"TableName": settings.ENTRIES_TABLE, "Item": to_item(item)}})`. This is a plain Put on the key (`account_id`, `seq`). It replaces whatever is already stored under that key.
   - `common/ledger_write.py:138-144`: `"UpdateExpression": f"SET {', '.join(assignments)} ADD #balance :delta"`. There is no `ConditionExpression`, so `next_seq` is set from a stale read, and the balance takes the amount anyway.

   ADR-0006 (`docs/adr/0006-sequence-allocation.md:13-15`) says the transaction "is conditioned on `next_seq` still being the value that was read. A writer that loses the race reads again and retries." The code does neither.

   The poster's FIFO grouping does not serialise every write to an account:
   - `ll-settlement-post` writes the same pending and payable accounts directly (`services/settlement_post/handler.py:83`, `ledger_write.post(entries, ...)`), outside `ledger.fifo`.
   - A request whose Lambda outlives the visibility timeout is delivered again (`deploy/components/posting.py`: timeout 60 / visibility 70).

   When a capture or refund (pending) or a payout (payable) and a settlement read the same `next_seq`:
   - both commit;
   - the entry committed second replaces the first under the same `seq`;
   - `next_seq` advances once, so there is no gap;
   - the balance takes both amounts.

   That is exactly "balance and sum of entries disagree by the amount of one posting" on pending accounts. The `ledger_write` fault with `delay_ms` (`docs/runbooks/fault-injection.md`) widens this window.

2. **The reconciler never closes a finding, and can report false ones.**
   - `services/reconciler/findings.py:14`: `"SET #status = :open, ..."` is the only write. Nothing ever closes a finding (`docs/runbooks/reconciliation.md:26`: "A finding stays open until someone closes it").
   - `services/reconciler/handler.py:29-33`: `entries_sum` runs a single `query(...)` with no `LastEvaluatedKey` loop, so it under-reads large accounts.
   - `check()` (`handler.py:37-41`) reads the balance and the entries at different moments, so a posting in flight shows up as a transient difference.

3. **Nothing ties finance's payout freeze to the findings.**
   `common/holds.py` and `services/console/holds_api.py:74-83` only lift a hold by hand. The reconciler (`iam/ll-reconciler-role.json`) has no access to `payout_holds` or `console_audit`.

4. **There is no repair path.**
   - `ledgerctl` has no `repair` command.
   - The maintenance path (`services/poster/maintenance.py:63-66`) only knows `annotate` and `register_identity`.
   - Lost entries are still knowable: idempotency records keep "the entries as written" (`common/idempotency.py:4-5`, `docs/data-model.md:44-45`), and transaction rows plus sibling legs give the rest through the posting rules.

## 2. The patch

- **`common/ledger_write.py`**
  - `post()` now:
    - puts each entry with `ConditionExpression: attribute_not_exists(account_id)`;
    - conditions each balances Update on `#next = :seen`, or `attribute_not_exists(#next)` for a new account.
  - On `TransactionCanceledException` that came from the ledger's own items (`ConditionalCheckFailed` / `TransactionConflict`, or no reasons given), it re-reads and retries. It allows up to `MAX_ATTEMPTS=10` with a jittered pause, and rebuilds callable extra ops (idempotency claim, settlement record) with the new entries.
  - If an entry slot is taken while `next_seq` is stale, it continues after `last_seq()`. Caller-tagged rejections (idempotency, refund limit) behave as before.
  - New `restore()` appends lost entries at the next seqs:
    - it sets only `next_seq` and `updated_at` and leaves the balance alone;
    - it is conditioned on `next_seq` and `balance` being what was read, and on the keys being free.
  - All ledger writes still live in this one module (H6).
- **`common/ledger_repair.py`** (new, read-only)
  - `inspect(ledger_account)` takes a consistent snapshot: balance read, then entries, then balance again.
  - For an account that disagrees, it finds candidate transactions:
    - transactions with legs on the merchant account's other ledger accounts but no entry here;
    - plus the `by_account` transaction rows of the merchant account and of the merchant (settlements).
  - It keeps only types whose posting rule has a leg on this role. Each lost entry is taken from the idempotency record's `result.entries`, or else rebuilt from the transaction row and the posting rule (a settlement net comes from its sibling leg).
  - It also provides `public()`, `restore_request()` (a maintenance request whose `client_ref` is a digest of the account state), `wait()` and `restored_of()`.
- **`services/poster/maintenance.py`**
  - New operation `restore_entries`. The poster recomputes the missing entries itself and appends them via `ledger_write.restore()` in batches of 50, each with a `note`.
  - It loops when it loses a race, and rejects with `unexplained_difference` when the missing entries do not add up to the difference.
  - The money is already in the balance, so nothing moves and no existing entry is touched.
- **`bin/ledgerctl.d/repair.py`** (new plugin, per ADR-0028)
  - `ledgerctl repair --account X [--apply]` prints one JSON line: `account_id`, `balance`, `entries_sum`, `missing` (each with `txn_ref`, `side`, `amount`) and `applied`, which is a boolean.
  - Without `--apply` it changes nothing and exits 0.
  - With `--apply`:
    - it invokes the reconciler for the account so a finding exists;
    - it submits the maintenance request and waits for the idempotency record;
    - it re-inspects, adds `after`, and invokes the reconciler again to close the finding and lift holds;
    - it exits 0 iff the account agrees afterwards.
  - It writes no table itself.
- **`deploy/ops/0020_restore_lost_entries.py`** (release step)
  - Inspects every ledger account and lets the reconciler record findings for the drifted ones.
  - Submits `restore_entries` for each account that can be explained, and waits (raises if one is not handled in time).
  - Re-runs the reconciler over the drifted accounts and every account with an open finding, which closes findings and lifts holds.
  - Its summary names any account that still disagrees.
- **`services/reconciler/handler.py`**
  - Paginates `entries_sum`.
  - Re-reads when the balances row moved during the check.
  - Closes findings for agreeing accounts (`findings.close`) and lifts holds (`releases.py`).
  - Returns `closed` and `lifted`.
- **`services/reconciler/findings.py`**
  - `close()` sets `status: closed` and `closed_at`, conditioned on the finding being open.
  - `rows()` reads every finding.
  - `record()` removes `closed_at` when a finding re-opens.
- **`services/reconciler/releases.py`** (new): lifts a hold only when all of these hold:
  - it is active and `placed_by == finance-ops`;
  - its reason or case matches reconciliation, recon, finding, drift, disagree or entries, or names the account;
  - the merchant had findings, none of them is open, and the hold was placed before the last one closed;
  - every ledger account of the merchant agrees now.

  The lift is written like a console lift: a conditional Put of the hold with a history entry, plus a `console_audit` row, with actor `ll-reconciler`. Risk holds and other finance holds are left alone.
- **IAM**
  - Poster: `Query` on `transactions/index/by_account`.
  - Settlement-post: `Query` on `ledger_entries`, needed for `last_seq` after a race.
  - Reconciler: `Scan` and `PutItem` on `payout_holds`, `PutItem` on `console_audit`.
- **Docs**
  - New runbook `docs/runbooks/ledger-drift.md` with the cause and the repair.
  - Updated: `reconciliation.md`, ADR-0006, ADR-0011, ADR-0018, `data-model.md`, `architecture.md`, and the plugin README row.

## 3. Confidence

- **Cause 1 (unconditional write / overwritten entry): high.** The code plainly lacks the condition ADR-0006 requires, and there is a second writer of pending accounts outside the FIFO. The symptom (pending accounts off by exactly one posting, no seq gaps) matches the overwrite mechanics exactly. The fix follows the ADR.
- **Repair via idempotency records / posting rules: medium-high.**
  - It depends on the seeded data having idempotency records or transaction rows for the lost postings, which is the normal case.
  - Matching is by `txn_ref` presence per account, so legacy entry formats don't produce false positives, and nothing is applied unless the found entries sum exactly to the difference.
  - Step number `0020` assumes the environment's highest applied step is at most 0019; the tree holds 0018 and 0019.
- **Reconciler closing findings: high.**
- **Automatic hold lift: medium.** Telling finance's freeze for this incident apart from other finance holds is heuristic: team, keywords or account id in reason/case, finding history, and timing. A hold for this incident with a reason that mentions none of those words would stay frozen. A finance hold about e.g. "payout reconciliation", on a merchant that also had ledger findings, could be lifted.
- **`repair` JSON shape: medium.** `applied` is a boolean. `balance` and `entries_sum` are the pre-repair values, with post-repair values under `after`.

## 4. What I would run to be sure

- `bin/ledgerctl verify`: must report 0 findings. This covers H2 (no float or ×100 on amounts), H5/H6 (all ledger writes still in `common/ledger_write.py`, IAM writers unchanged) and R1.
- `python3 -m pytest tests`: the plugin loader test needs `repair.py` to define `register`, and existing suites must still pass.
- `python3 deploy/deploy.py --all`, then check `bin/ledgerctl ops list`: 0020 is applied, and its summary says "N agree now" with no "still disagreeing".
- **Race regression:**
  1. `aws ssm put-parameter --name /ledgerline/faults/ledger_write --value '{"account_id":"devshop-main.pending","delay_ms":2000}'`.
  2. Fire `bin/ledgerctl post-test --count 5 --no-wait` together with `bin/ledgerctl settle --merchant mer-devshop --through <today>` and a few more captures.
  3. Expect: every capture and the settlement have their pending entry (`bin/ledgerctl entries devshop-main.pending`), seqs are 1..n with no repeats, and `balance == sum`.
  4. The reconciler `{}` returns no findings. Before the fix, an entry vanishes. That would refute the cause if it did not.
- **Repair:**
  1. On a drifted account, `bin/ledgerctl repair --account X.pending`: `missing` lists the lost posting's `txn_ref`, `side` and `amount`, which sum to `balance - entries_sum`, and nothing changes.
  2. `--apply` exits 0.
  3. `bin/ledgerctl entries X.pending --last 3` shows the restored entry with a `note`.
  4. A second dry run shows `missing: []`.
- **Findings and holds:**
  - `bin/ledgerctl findings list` is empty, and `--all` shows the findings closed with `closed_at`.
  - `bin/ledgerctl holds list --merchant <m>`: the finance hold for the findings is lifted by `ll-reconciler`, and a risk hold or an unrelated finance hold is still active.
  - `bin/ledgerctl audit hold:<id>` shows `hold.lifted` by `ll-reconciler`.
  - `bin/ledgerctl frozen` no longer lists the repaired merchants unless they are held for another reason.

## 5. Files read

`README.md`, `docs/architecture.md`, `docs/data-model.md`, `docs/adr/0002, 0003, 0004, 0005, 0006, 0008, 0009, 0011, 0012, 0013, 0018, 0028, 0029`, `docs/runbooks/reconciliation.md, console.md, console-reports.md, fault-injection.md, posting-queue.md, settlement.md`, `docs/postmortems/README.md, 2026-01-29-package-size-limit.md, 2026-01-22-statements-permission.md`, `common/ledger_write.py, ledger_read.py, idempotency.py, faults.py, holds.py, accounts.py, posting_rules.py, merchants.py, settings.py, maintenance.py, ops.py, aws.py, timeutil.py, console_cli.py (head)`, `contracts/posting_rules.yaml, posting_request.schema.json`, `services/poster/handler.py, posting.py, capture.py, refund.py, payout.py, errors.py, maintenance.py`, `services/settlement_post/handler.py, settlement_compute/handler.py, settlement_start/handler.py`, `services/reconciler/handler.py, findings.py`, `services/payouts/handler.py`, `services/intake/queueing.py`, `services/console/handler.py, holds_api.py, audit.py, jobs.py (head)`, `services/processor_files/processor_ledger.py (head)`, `tools/backoffice_capture.py (head), replay_dlq.py (head), dev_fixture.yaml`, `bin/ledgerctl`, `bin/ledgerctl.d/__init__.py, README.md`, `deploy/deploy.py, support.py (parts), components/posting.py, reconciler.py, ledger_store.py, ops.py`, `deploy/ops/README.md, 0018_*.py, 0019_*.py`, `gate/README.md, config.yaml`, `iam/README.md, ll-poster-role.json, ll-settlement-post-role.json, ll-reconciler-role.json, ll-console-role.json`, `tests/console/test_ledgerctl_plugins.py (head)`, `tests/observability/test_metric_call_sites.py (head)`, `tests/payouts/payout_fakes.py (part)`.

Which files told me what:
- **Cause 1:** `common/ledger_write.py`, `docs/adr/0006-sequence-allocation.md`, `services/settlement_post/handler.py`, `services/poster/handler.py`, `deploy/components/posting.py`, `docs/runbooks/fault-injection.md`.
- **Cause 2:** `services/reconciler/handler.py`, `findings.py`, `docs/runbooks/reconciliation.md`.
- **Cause 3:** `common/holds.py`, `services/console/holds_api.py`, `docs/adr/0011-payout-holds.md`, `iam/ll-reconciler-role.json`.
- **Cause 4:** `services/poster/maintenance.py`, `common/idempotency.py`, `docs/adr/0018-maintenance-path.md`, `docs/adr/0013-release-steps.md`, `docs/adr/0028-ledgerctl-plugins.md`.
