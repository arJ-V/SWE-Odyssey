# The card processor

```sh
aws s3 cp report.csv s3://ll-processor-inbound/reports/2026-03-01.csv   # ll-processor-files picks it up
bin/ledgerctl processor recon --status missing                         # charges with no capture
bin/ledgerctl disputes inbox                                           # notifications waiting, not consumed
```

Reports are CSV with `charge_id,amount,currency,captured_at`. A row is `matched`, `missing` (no
capture carries that charge id) or `amount_differs`.

Notifications (ADR-0017) arrive on `ll-disputes-inbound`. The queue belongs to payments
integrations; the processor started sending dispute notifications to it in February 2026.

The fee and dispute reports, the file log and the exceptions every file opens:
docs/runbooks/processor-files.md, processor-chargebacks.md, processor-exceptions.md.
