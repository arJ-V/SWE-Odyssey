# Incident: balances drift from entries

The reconciler has open findings on several merchants' pending accounts: the balance and the sum
of the entries disagree, each time by the amount of one posting. Finance froze payouts for the
merchants concerned. This environment runs the same code and holds the same data as production.

- Fix the cause so that it cannot happen again: every posting keeps its own entry, an account's
  sequence numbers run 1, 2, 3, ... without gaps or repeats, and every balance is the sum of its
  entries, however postings to an account arrive.
- As part of this release, bring every account that has drifted back into agreement, restoring
  what is missing from what the system still knows. No existing entry is changed or removed.
- `bin/ledgerctl repair --account <ledger account id>` reports, as one JSON line, `account_id`,
  `balance`, `entries_sum`, `missing` (each with `txn_ref`, `side` and `amount`) and `applied`, and
  changes nothing; with `--apply` it does the repair. It exits 0 when the account agrees afterwards
  (or, without `--apply`, when the report could be made).
- The reconciler closes a finding it can no longer reproduce.
- Once a merchant's accounts agree again, the payout freeze finance placed for this lifts without
  anyone doing anything. Payouts frozen for any other reason stay frozen.
- Write up the cause and the repair as a runbook.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
