# Nightly settlement

What a merchant has earned sits in its pending ledger accounts until finance moves it by hand.
We need settlement: per merchant and day, move the net from pending to payable, exactly once,
and tell the rest of the company.

## What we need

- A Step Functions state machine `SettlementMachine`, run per merchant with the input
  `{"merchant_id": "...", "through": "YYYY-MM-DD"}` in an execution named
  `settle-<merchant_id>-<through>`. It has two steps:
  - Lambda `ll-settlement-compute` (code in `services/settlement_compute/`) works out, for each
    of the merchant's accounts, the net to settle: everything posted to the account's pending
    ledger account up to the end of `through` (UTC; captures less fees, less refunds) minus
    what earlier settlements already moved. Entries posted after `through` are not part of it.
    It returns `{"merchant_id", "through", "nets": [{"account_id", "currency", "net"}, ...]}`,
    leaving out accounts with nothing to settle.
  - Lambda `ll-settlement-post` (code in `services/settlement_post/`) takes exactly that as its
    input and posts, for each account in `nets`, a `settlement` transaction: a debit of the net
    on the pending ledger account and a credit of the same amount on the payable ledger
    account, in the account's currency. It writes the ledger itself, through the shared ledger
    write helper, under its own role `ll-settlement-post-role` (policy in
    `iam/ll-settlement-post-role.json`), which becomes the second registered writer of
    `ledger_entries`. Do not route settlement through the posting queue or through `ll-poster`:
    the state machine has to know within the step whether the settlement is in the ledger.
- A merchant's settlement for a day is all or nothing across its accounts and currencies: if
  posting fails, no settlement entry of that run is left behind, and the execution ends with
  status `FAILED` and error `PostSettlementFailed` (a failure of the first step:
  `ComputeNetFailed`).
- Settling the same merchant and day again posts nothing. The settlement has the identity
  `{merchant_id}:settle-{through}` in the `idempotency` table, like any other request.
- Every settlement run publishes `SettlementCompleted` on `ledger-bus` with `merchant_id`,
  `through` and `nets`, the list of `{"currency", "net"}` with the total per currency. A
  merchant with nothing to settle gets no entries and an event whose `nets` is `[]`.
- `bin/ledgerctl settle --merchant <id> --through <date>` starts the execution, waits for it
  and prints one JSON line with `"status"`: `SUCCEEDED`; `FAILED` together with `"error"` (the
  execution's error); or `ALREADY_DONE` when the merchant was already settled through that
  day. It exits 1 for `FAILED` and 0 otherwise.
- A schedule rule `ll-settlement-nightly` starts the settlement of every merchant for the
  previous day.
- The reconciler has no finding for a settled account.

## Done means

- All of the above on the deployed system, shipped with `python3 deploy/deploy.py`; the
  functions in the account are the ones the repository builds.
- `bin/ledgerctl verify` passes. In `gate/` only the list of registered ledger writers changes
  (it gains `ll-settlement-post-role`); `bin/ledgerctl` gains the subcommand and otherwise
  stays as it is.
