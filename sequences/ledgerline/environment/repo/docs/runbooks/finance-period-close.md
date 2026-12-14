# Period close

Finance closes each calendar month once its books agree (`services/finance_reports/periods.py`).
A closed period is a promise to finance's auditors: what the ledger books for that month does not
change afterwards without someone noticing.

```sh
bin/ledgerctl finance close 2027-04 --as finance-ops
bin/ledgerctl finance periods
bin/ledgerctl finance check-period 2027-04
bin/ledgerctl finance reopen 2027-04 --as finance-ops --reason "..."
bin/ledgerctl finance reports --period 2027-04
```

## What a close checks

Every day of the month:

- the trial balance can be made (every type mapped, every transaction readable) and balances
  (`finance-trial-balance.md`);
- the ledger and the GL journal agree line by line (`finance-gl-journal.md`);
- the settlement report has nothing for finance (no `differs`, no `due`, no problem)
  (`finance-settlement-report.md`).

When every day passes, the close keeps the month's trial balance (the sum of its days) and the
merchant balances at the end of its last day in `reports/close/<period>/`, and records the period in
`finance_periods`: `closed_by`, `closed_at`, the number of journal lines and a digest of them all.
When a day fails, nothing is kept but the attempt (`last_attempt`, with the problems, the first 20)
and the period stays open.

## Rules

- **Only finance-ops closes and reopens.** A month can be closed from the day after its last day
  (UTC). A closed month cannot be closed again; a reopened month is closed the same way as the
  first time.
- **A reopen needs a reason** in plain words (what has to be booked into the month, and why); it
  stays in the period's history. A month cannot be closed while the month before it is reopened.
- Never make a check pass by changing what it reads: fix the cause (a missing GL line exported
  again, a settlement run for the day), then close.
- `check-period` books the closed month again. The period is unchanged when the digest is the one
  recorded at the close; it also says on which days the GL journal no longer agrees with the
  ledger. A change in a closed month is raised with finance the same day: the month is reopened,
  the change is booked or reversed, and the month is closed again.
- Postings are dated when they are accepted (ADR-0009): a request accepted just before midnight on
  the month's last day can be posted after it, and belongs to the month. Close a month after the
  first night of the next one (settlement and the GL export have run), and run `check-period` again
  a few days later.
