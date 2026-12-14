# The GL journal against the ledger

`ll-gl-export` books journal lines from the ledger's events as they arrive (`gl_journal`, ADR-0014).
`ledgerctl finance gl-compare` books the same day from the ledger itself (`common/journal.py`) and
compares the two journals line by line (`services/finance_reports/gl_compare.py`).

```sh
bin/ledgerctl finance gl-compare --date 2027-04-13
bin/ledgerctl finance gl-compare --date 2027-04-13 --json      # with totals per GL account and currency
```

| Problem | Meaning |
|---|---|
| `missing_in_gl` | the ledger books the line; the GL journal does not have it |
| `missing_in_ledger` | the GL journal has a line that no transaction posted that day books |
| `differs` | the same line with another GL account, side, amount or currency (both shown, `ledger/gl`) |
| `unmapped_in_gl` | the GL export booked the transaction as unmapped, the ledger books it |

## Rules

- The two journals share the mapping, so they agree when every event reached the GL export once and
  was read as the ledger posted it. They can still both be wrong the same way: the mapping itself
  is the trial balance's to check (`finance-trial-balance.md`).
- `missing_in_gl` for every line of some transactions: the GL export did not receive their events.
  Check that the event's detail-type is in the export's rule (`DETAIL_TYPES` in
  `deploy/components/gl_export.py`) and that the function did not fail on it. A new event that
  moves money is added to the rule and mapped in the same release.
- `differs` on `currency`: the event did not carry the currency the ledger recorded, and the GL
  export took the default. The ledger's side is the transaction's own currency, else its
  merchant's.
- `missing_in_ledger`: a line booked under the wrong day (the GL export dates a settlement by when
  it received the event), or an event published for something that was never posted. Never delete
  a journal line to make the two agree: find which side is wrong first.
- A day that does not agree is not exported again until it does; a closed period whose journal no
  longer agrees is reported by `finance check-period` (`finance-period-close.md`).
