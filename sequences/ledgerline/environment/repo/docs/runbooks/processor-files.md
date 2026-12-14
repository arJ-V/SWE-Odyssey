# The processor's files

The processor drops one CSV per kind and day into `s3://ll-processor-inbound/`; each notifies
`ll-processor-files` (`services/processor_files/`). Formats: `processor_formats.py`.

| Prefix | What | Amounts |
|---|---|---|
| `reports/` | settlement report: the charges it settled | minor units |
| `fees/` | fee report: interchange, scheme fee, processing fee, total, per charge | decimal, in the charge's currency |
| `disputes/` | dispute report: disputes opened, updated or decided (docs/runbooks/processor-chargebacks.md) | decimal, in the charge's currency |

```sh
bin/ledgerctl processor-files list --since 2027-04-01
bin/ledgerctl processor-files show fees/2027-04-13.csv
bin/ledgerctl processor-files fee-lines --day 2027-04-13 --status lines_differ
bin/ledgerctl processor-files reprocess fees/2027-04-13.csv
```

## Rules

- Every file is logged in `processor_files`: kind, day, digest, rows, counts, problems. The same
  body under the same key is read once; a resent file (another body) is read again and the log
  keeps the earlier digest. `reprocess` reads the stored object again regardless.
- A file without a column we read is refused whole and logged as refused. A row that cannot be read
  (no charge id, a currency that is not an ISO code, an amount finer than the currency's minor
  unit) is reported with its line number and skipped; the rest of the file is read.
- A charge is matched to its capture by the charge id (`common/processor.py`, ADR-0017).
- **Fee report.** A line is `matched`, `charge_missing`, `currency_differs` (the capture is in
  another currency) or `lines_differ` (the parts do not add up to the total). A matched line also
  has what we charged for the payment (the capture's `fee`) and the margin. A negative margin is
  reported in the day's summary (`below_cost`), not raised: contracted prices are sales' decision.
- Amounts are read and printed with `common/money.py` in the line's currency. Summaries are per
  merchant and currency; nothing adds two currencies.
- Every failed check opens an exception (docs/runbooks/processor-exceptions.md).
