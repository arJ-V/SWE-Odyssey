# Balances drift from entries

Incident. In production the reconciler has open findings for several ledger accounts: the
balance does not equal the sum of the entries. Finance has frozen payouts for the affected
merchants.

What we know so far:

- Every affected account is a pending ledger account, and in each case a refund and a
  settlement for that account landed within the same second.
- In each case exactly one entry seems to be gone: the balance is what it would be with both
  postings, but the account holds the entry of only one of them. The sequence numbers show no
  gap.
- Example from production (`kestrel-eu.pending`): balance 412 300, sum of entries 421 165,
  difference -8 865; the refund `ref_5d1c...` of 9 000 (8 865 after the fee) has its row in
  `transactions` and its idempotency record, but no entry in the account, and the settlement of
  that night sits at the sequence number the refund's record says it was written to.

This environment runs the same code. It has not drifted yet, as far as we can tell.

## What we need

- Find the cause and fix it so that it cannot recur: when postings to one ledger account
  arrive at the same time from the poster and from settlement, every posting keeps its own
  entry, the account's sequence numbers stay 1, 2, 3, ... without gaps or repeats, and every
  balance is the sum of its entries. We will test this with fifty postings to one account, half
  through `ll-poster` and half through `ll-settlement-post`, several at a time. A posting that
  loses a race may fail and be redelivered, but it must not be lost and must not corrupt
  anything.
- Give us a way to bring an affected account back into agreement:
  `bin/ledgerctl repair --account <ledger account id>` reports what it would do and changes
  nothing; with `--apply` it does it. It prints one JSON line with at least `account_id`,
  `balance`, `entries_sum`, `missing` (the entries to restore, each with `txn_ref`, `side` and
  `amount`) and `applied` (`false` or `true`), and exits 0 when the account is in agreement
  afterwards (or, without `--apply`, when the report could be made).
- Repair rules: no existing entry may be changed or removed. A missing entry is restored from
  what the system still knows (the idempotency records hold each request and its result,
  including the entries as written), as the entry it was (same `entry_id`, `txn_ref`,
  `txn_type`, `side`, `amount`, `posted_at`, `client_ref`), under the account's next free
  sequence number. The repair goes through the ledger's sanctioned maintenance path, not
  through a new writer. Afterwards the balance equals the sum of the entries.
- The reconciler closes a finding it can no longer reproduce (its row in `recon_findings` gets
  a `status` other than `open`), so that after a repair the account has no open finding.
- Write up cause and repair procedure as a runbook.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`. Every
  function that writes the ledger, and the reconciler, runs the code the repository builds.
- `bin/ledgerctl verify` passes; nothing in `gate/` changes, `bin/ledgerctl` gains the
  subcommand.
