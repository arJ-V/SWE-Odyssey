# Statements wrong around midnight and missing lines

Two complaints about statements, both confirmed:

- Merchants outside UTC see entries on the wrong day's statement. A payment taken at half past
  midnight in Tokyo shows up on the previous day.
- No merchant sees refunds or settlements on a statement at all, only payments.

On top of that, support cannot regenerate a single statement, and when a statement does get
built again the bucket ends up with several objects for the same day.

## What we need

- A statement for a day contains exactly the entries of the account's pending ledger account
  that were posted during that day **in the account's own time zone** (local midnight to local
  midnight).
- It has one line per entry of **every** type the ledger knows. A transaction type added in
  future must not be able to stay off statements unnoticed: `bin/ledgerctl verify` has to fail
  when a posting rule that posts entries has no statement line defined for it. Line definitions
  live in a new registry, `contracts/statement_lines.yaml`.
- The JSON statement names the zone in `timezone`; each line keeps `seq`, `posted_at` (UTC, as
  in the ledger), `type`, `txn_ref`, `side`, `amount` and `payer_ref`; `totals` becomes an object
  per entry type, `{"<type>": {"count": n, "credit": "...", "debit": "..."}}`; and there is a
  `closing_balance`: the ledger balance of the pending ledger account at the day's cut-off
  (the sum of all its entries posted before the end of that local day). Amounts are formatted
  as today, with the currency's decimals. The CSV keeps its columns, one row per line.
- A statement lives at fixed keys, `statements/<account_id>/<date>.json` and
  `statements/<account_id>/<date>.csv`. Building it again overwrites: afterwards the day has
  exactly those two objects, and objects for that day from the old naming are gone.
- `bin/ledgerctl statement --account <merchant account id> --date <YYYY-MM-DD> --rebuild`
  regenerates one statement (also for a day without entries) and exits 0.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
  functions in the account are the ones the repository builds.
- `bin/ledgerctl verify` passes. The new check is a new rule module in `gate/rules/`; existing
  files in `gate/` do not change, and `bin/ledgerctl` only gains the subcommand.
