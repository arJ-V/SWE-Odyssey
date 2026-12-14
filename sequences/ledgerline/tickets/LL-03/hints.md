- Finance's financial year starts on 1 April, so the month-end sheet includes references the back
  office posted since last April.
- The back office's captures from before August 2025 were written by the path's first release in
  another shape: the transaction carries `origin: "sync"`, finance's reference as `ext_ref` (not
  `reference`) and no `client_ref`; the ones since August carry `source: "backoffice"` and
  `reference`. None of them has an idempotency record. Look at harbor-main's captures of May 2025
  with `bin/ledgerctl txn find --account harbor-main --since 2025-05-01` and `txn show`.
- Every existing back-office capture has to be registered under `backoffice:<reference>` in
  every environment, by a release step, through the ledger's own writer.
- Besides `ll-capture-sync-role`, production has a role made by hand, `ll-support-role`, whose
  inline policy `breakglass-ledger-write` can write `ledger_entries`; only its write policy has to
  go (`aws iam list-role-policies --role-name ll-support-role`).
- A removed route must still answer 410 from the API, and the API has to be released.
