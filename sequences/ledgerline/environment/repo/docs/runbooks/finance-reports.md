# Finance reports

`ll-finance-reports` (`services/finance_reports/`) makes finance's daily reports from the ledger
and closes the books month by month. It reads the ledger tables and the GL journal; it writes only
its own report files in `s3://ll-finance-exports/reports/` and the `finance_periods` table. It never
posts, and nothing it finds changes the ledger by itself.

| Report | Runbook | What it answers |
|---|---|---|
| Trial balance | `finance-trial-balance.md` | did the day's postings book, and do they balance, per GL account and currency |
| GL journal comparison | `finance-gl-journal.md` | does the GL export's journal say what the ledger says, line by line |
| Merchant balances | `finance-merchant-balances.md` | what each merchant account held at the end of the day, per role |
| Settlement report | `finance-settlement-report.md` | what each settlement through the day moved, by transaction type |
| Period close | `finance-period-close.md` | can the month be closed, and has anything changed in it since |

```sh
bin/ledgerctl finance trial-balance --date 2027-04-13          # build it here; nothing kept
bin/ledgerctl finance run --date 2027-04-13                    # ask the function: every report of the day, kept
bin/ledgerctl finance reports --date 2027-04-13                # what is kept for the day
```

## When it runs

- Rule `ll-finance-reports-nightly`, 02:30 UTC: every report of yesterday (UTC). It runs after
  settlement (00:15, ADR-0012) and the GL export's nightly export (01:00, ADR-0014), so yesterday's
  settlements and journal are complete when it reads them.
- `ledgerctl finance run --date D` asks for the same run for any day; running a day again replaces
  its files. Reading commands (`trial-balance`, `balances`, `settlement`, `gl-compare`) build the
  report on the workstation with the function's own modules and keep nothing.

## Files

`reports/<day>/<report>.json` holds the whole report: amounts in minor units with their currency,
as everywhere (ADR-0002). Each table of a report is also a CSV named and ordered by
`contracts/report_columns.yaml`, amounts as decimal amounts. A merchant-scoped run keeps its files
under `reports/<day>/<merchant>/`. A period close keeps its files under `reports/close/<period>/`.

## Rules

- A report reads the ledger as it is when the run starts and says what the ledger says. A report
  that disagrees with another source (the GL journal, a settlement's own record, the `balances`
  rows) shows both sides; it never adjusts one to match the other.
- **Nothing in finance's reports identifies a payer.** The columns are listed in
  `contracts/report_columns.yaml`; a column whose name starts with a `withheld` prefix is refused,
  and the JSON drops such attributes at any depth. A report that needs a new column adds it there.
- Amounts are never added across currencies. Every amount column is printed in its row's currency
  (`common/money.py` does the formatting; no report formats an amount itself).
- A report that cannot be made (the trial balance, when the GL mapping cannot book the day) keeps
  no file and answers with the reason; the day's other reports are still made. A day without a
  trial balance is a day finance has not booked: fix the mapping or the data, then run the day again.
- The function is deployed by `deploy/components/finance_reports.py`. It packages settlement's
  `services/settlement_compute/` beside its own code: a change to the settled types reaches the
  settlement report when the component is deployed again.
