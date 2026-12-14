# Settlement report

For one settlement day: each merchant account's settlement through that day, its net, and what the
net is made of, by transaction type (`services/finance_reports/settlement_report.py`).

```sh
bin/ledgerctl finance settlement --date 2027-04-13
bin/ledgerctl finance settlement --date 2027-04-13 --merchant mer-example --entries
```

The exit status is 0 when nothing needs finance (every row `settled`, no problem), 1 otherwise.

## Which types

The types are settlement's own: the report reads `SETTLED_TXN_TYPES` from
`services/settlement_compute/handler.py`, the list `ll-settlement-compute` nets by (ADR-0012). Every
settled type but the settlement itself has a column. Entries on a pending account of a type
settlement does not move, posted since the previous settlement's day, are listed as **left on
pending**: money that no settlement will move to payable while its type is not in the list.

## Columns

| Column | Meaning |
|---|---|
| `settlement_ref`, `net` | the settlement through the day: the debit on the account's pending ledger account under the client reference `settle-<day>` |
| one per settled type | the entries of that type the settlement covered that the previous settlement had not |
| `carried` | expected less the columns: what earlier settlements left behind (or took ahead) |
| `expected` | what `ll-settlement-compute` would compute from the entries the settlement found (before it in the sequence): settled types posted up to the end of the day, less every earlier settlement |
| `status` | `settled` (net = expected), `differs`, `due` (no settlement, something was due), `nothing_due` |

`settlement-entries.csv` lists the entries each net is made of: account, sequence number, when
posted, transaction, type, side, amount.

## Rules

- **The report reads settlement's list; it does not keep one.** A type added to the settled types is
  a column at the next deploy of `finance_reports`. A type that changes what a merchant is owed and
  is not settled shows as left on pending on the report of the day it was posted: add it to the
  settled types (ADR-0012), and check where its money went.
- `differs` is never corrected on the report. Find the entries (`--entries`, `ledgerctl entries
  <account>.pending`) and the settlement's own record (`ledgerctl txn show <settlement_ref>`). A
  settlement that moved too little leaves the rest for the next one, which then shows it as `carried`.
- An entry accepted before midnight and posted after that night's settlement ran belongs to the
  next settlement: it appears in the next day's columns with its own `posted_at`.
- The settlement's transaction row records the net per currency (`nets`); a row whose nets are not
  the sum of its entries is listed as a problem.
- `due` on the day itself is normal until the night's settlement has run. The nightly report runs
  for yesterday, after settlement.
