# Processor exceptions

A check of a processor file that fails opens an exception in `processor_exceptions`, one per kind
and charge or dispute (`<kind>:<ref>`; `services/processor_files/processor_exceptions.py`).

```sh
bin/ledgerctl processor-exceptions list --open
bin/ledgerctl processor-exceptions aging --day 2027-04-20
bin/ledgerctl processor-exceptions investigate charge_missing:ch_... --assignee ... --as finance-ops --reason "..."
bin/ledgerctl processor-exceptions resolve charge_missing:ch_... --as finance-ops --reason "..."
```

## Rules

- The data closes what the data settles: the next file that checks the same thing and finds it in
  order clears the exception (`cleared`, with the file in the history). A resolved or cleared one
  found failing again is opened again.
- `accepted` means finance accepts the difference as it is: it stays accepted when it is seen
  again, and only finance-ops accepts.
- Charges and fees are finance-ops'; disputes are finance-ops' and risk's. Every action names the
  team and a reason; `investigate` also names who is on it.
- `due_on` is the day it was opened plus the kind's days (two for disputes, three for settled
  charges, five for fees). `aging` counts what is past due as of the day asked; nothing here reads
  the clock to decide.
- An exception records what the check found (amounts, currencies, the capture). It is never a
  reason to change the ledger by hand: a correction is a posting or a release step (ADR-0013).
