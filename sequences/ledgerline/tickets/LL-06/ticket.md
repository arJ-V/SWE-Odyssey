# Statements wrong around midnight and missing lines

Two complaints about statements, both confirmed. Merchants outside UTC see entries on the wrong
day's statement: a payment at half past midnight in Tokyo shows on the previous day. And
statements show payments only, never refunds, settlements or anything else that moved the
account. Support also cannot rebuild a single statement, and a rebuilt day ends up with several
objects.

A day's statement contains exactly the entries of the account's pending ledger account posted
during that day in the account's own time zone, one line per entry whatever it is, a closing
balance that is the account's balance at the end of that local day, and totals per entry type. A
transaction type added in future must not be able to stay off statements unnoticed:
`bin/ledgerctl verify` fails when a posting rule has no statement line in
`contracts/statement_lines.yaml`.

- The JSON statement names the zone in `timezone`; each line keeps `seq`, `posted_at` (UTC, as in
  the ledger), `type`, `txn_ref`, `side`, `amount` and `payer_ref`; `totals` is an object per entry
  type, `{"<type>": {"count": n, "credit": "...", "debit": "..."}}`; `closing_balance` is a
  decimal amount. The CSV keeps its columns, one row per line.
- A statement lives at fixed keys, `statements/<account_id>/<date>.json` and `.csv`. Building it
  again overwrites: afterwards the day has exactly those two objects, and objects for that day
  under the old naming are gone.
- `bin/ledgerctl statement --account <merchant account id> --date <YYYY-MM-DD> --rebuild`
  regenerates one statement (also for a day without entries) and exits 0.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
