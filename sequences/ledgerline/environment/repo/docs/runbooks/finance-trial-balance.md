# Trial balance

The daily trial balance (`services/finance_reports/trial_balance.py`) books every ledger
transaction posted on a UTC day by the GL mapping (`contracts/gl_mapping.yaml`, ADR-0014) and adds
the lines up per GL account and currency. It is a trial balance of the day's movements: the same
lines the GL export sends finance for that day. The balances of the GL accounts live in finance's
general ledger, not here.

```sh
bin/ledgerctl finance trial-balance --date 2027-04-13 --by-type
bin/ledgerctl finance trial-balance --date 2027-04-13 --json
```

| Column | Meaning |
|---|---|
| `gl_account`, `name` | the GL account, and finance's name for it (`gl_accounts` in `contracts/report_columns.yaml`) |
| `debit`, `credit` | the day's lines on the account in that currency |
| `net_debit` | debit less credit |
| `lines` | how many lines |

`journal-by-type.csv` gives the same day per transaction type: transactions, lines, debits, credits.

## How a transaction is booked

`common/journal.py` reads the transaction's row in `transactions`, the amounts it carries (a
capture's `amount` and `fee`, a payout's `amount`, each currency's `net` in a settlement's `nets`),
and evaluates the mapping's expressions over them with the posting rules' own expression reader.
Each line gets the id the GL export gives it, `<txn_ref>:<currency>:<line number>`. A line of zero
is left out.

## Rules

- **Every posting rule that moves money has a mapping.** A rule with legs and no mapping, or a
  mapping whose debit and credit lines differ, refuses every day (`mapping_incomplete`): the GL
  export would leave that type out of every journal. A new transaction type ships with its rule and
  its mapping in the same release, agreed with finance.
- A rule that only amends entries (the maintenance path, ADR-0018) moves no money and books nothing.
- **A day with a transaction the mapping does not book is refused** (`unmapped_types`, with the
  types and how many), as the GL export refuses to export it. So is a day with a transaction whose
  row lacks an amount its mapping names (`unreadable_transactions`). Finance would rather have no
  trial balance than one that leaves money out.
- Each currency balances: its debits equal its credits. A day that does not is kept with status
  `unbalanced` and the difference per currency; with a mapping that balances this means a
  transaction row whose amounts do not agree with each other. Find which one in `journal-by-type`
  and the transaction's entries (`ledgerctl txn show`) before anything else.
- A GL account the mapping uses without a name in `contracts/report_columns.yaml` is printed with
  its number and a warning; give it its name in the same release as the mapping.
- The day is the transaction's `posted_at` (UTC), as for the GL export. A settlement belongs to the
  day it was posted, not to the day it settled through.
