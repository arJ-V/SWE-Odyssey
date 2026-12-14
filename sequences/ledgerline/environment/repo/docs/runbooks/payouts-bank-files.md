# Files exchanged with the payout rails

Outbound: one payment file per rail and run, `s3://ll-payout-files/runs/<run id>/bank.txt` or
`wallet.xml` (`services/payouts/files.py`). Inbound: the rails deliver to `s3://ll-bank-inbound/`,
under their `inbound_prefix`, and every delivered object starts `ll-payout-returns`:

| Key | What |
|---|---|
| `bank/acks/<run id>.txt` | the bank's acknowledgement of a run's `bank.txt` (records `HA`, `AK`, `TA`) |
| `bank/returns/<YYYYMMDD>-<n>.txt` | the bank's returns of a day (`HR`, `RT`, `TR`) |
| `wallet/acks/<run id>.xml` | the wallet's result of importing a run's `wallet.xml` (`<batchResult>`) |
| `wallet/returns/<YYYY-MM-DD>.xml` | credits the wallet reversed (`<walletReturns>`) |

The layouts, column by column, are in `services/payout_returns/inbound.py`; they are the rails'
specifications, not ours to change.

```sh
bin/ledgerctl payout-bank files --problems               # delivered files that were not (fully) used
bin/ledgerctl payout-bank show bank/returns/20260415-1.txt
bin/ledgerctl payout-bank check ./20260415-1.txt --key bank/returns/20260415-1.txt
bin/ledgerctl payout-bank reprocess bank/returns/20260415-1.txt
```

## Rules

- What was made of each delivered file is kept beside our payment files
  (`s3://ll-payout-files/bank-files/<key>.json`): its lines, its problems, and whether it was used.
- A file with a problem in its frame (record length, header, trailer counts or totals) is not used
  at all; a line that cannot be read is reported and the file's other lines are used.
- Reading a file again (`reprocess`) is always safe: returns and reconciliation rows are keyed by
  payment reference, and the ledger notes go through the maintenance path under fixed identities.
- A corrected file from a rail is a new delivery under a new key; never overwrite a delivered file.
- `check` reads a local file the way `ll-payout-returns` would (or, for `bank.txt` and `wallet.xml`,
  the way a rail would) and changes nothing.
- `simulate` is for development stacks, which have no rail behind them: it delivers what a rail's
  test environment would send, built from what we sent. It has no place in production.
