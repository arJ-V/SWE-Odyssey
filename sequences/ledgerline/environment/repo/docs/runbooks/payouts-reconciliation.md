# Payout reconciliation

Each rail acknowledges every payment file we send, line by line. `ll-payout-returns` compares the
acknowledgement with our own file for the run and with the ledger, and keeps one row per payment
reference in `payout_recon` (`services/payout_returns/recon.py`).

```sh
bin/ledgerctl payout-recon list --exceptions             # what finance has to look at
bin/ledgerctl payout-recon run 2026-04-13                # one run, line by line, with the rails' answers
bin/ledgerctl payout-recon overdue                       # payouts the rails should have acknowledged by now
```

| Status | Meaning |
|---|---|
| `accepted` | the rail took the line as we sent it |
| `rejected` | the rail refused it; it is also a return (`payouts-returns.md`) |
| `amount_differs`, `account_differs`, `currency_differs` | the rail acknowledged something else than we sent |
| `unknown_reference` | the rail answered for a reference that is not one of our payments |
| `not_acknowledged` | a line of our file that the acknowledgement leaves out |
| `returned` | returned later; stays so whatever arrives after |

## Rules

- Our side is what we sent: the run's payment file as the rail received it, and what the ledger
  posted under each reference. A difference is never corrected in our file or in the ledger to
  match the rail: find out which side is wrong first.
- An acknowledgement whose trailer does not agree with its lines is not used at all
  (`ledgerctl payout-bank files --problems`); ask the rail for a corrected file.
- `overdue` lists payouts sent without an answer past the rail's `acknowledgement_due_days`
  (processing days after the day the rail processed the file, `contracts/payout_rails.yaml`).
  A payout still overdue the next processing day is raised with the rail; do not send it again
  before the rail confirms it did not pay it.
- `unknown_reference` and `*_differs` are exceptions until finance closes them with the rail; they
  never change a payout or a return by themselves.
