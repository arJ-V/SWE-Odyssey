# Settlement

Settlement moves what a merchant has earned from its pending ledger accounts to its payable
ledger accounts, per merchant account (ADR-0012).

```sh
bin/ledgerctl settle --merchant mer-example --through 2026-01-18
```

starts `SettlementMachine` for one merchant and day and prints one JSON line when the execution
has ended: `status` is `SUCCEEDED`, `FAILED` (with the execution's `error`) or `ALREADY_DONE`.
The exit status is 1 only for `FAILED`. `ll-settlement-start` does the same for every merchant
through yesterday at 00:15 UTC (rule `ll-settlement-nightly`).

- The execution is named `settle-<merchant>-<date>`. A merchant is settled through a day once;
  asking again changes nothing.
- `ComputeNet` (`ll-settlement-compute`) adds up, per merchant account, the pending entries of
  the settled types posted up to the end of the day (UTC) and the earlier settlements.
- `PostSettlement` (`ll-settlement-post`) posts the `settlement` entries of all the merchant's
  accounts in one ledger transaction and publishes `SettlementCompleted` with the net per
  currency. If it fails, nothing has been posted and the execution fails with error
  `PostSettlementFailed`; a failure of the first step is `ComputeNetFailed`.
