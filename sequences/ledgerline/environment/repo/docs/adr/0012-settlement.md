# ADR-0012: Settlement

Status: accepted (2025-02)

## Decision

- Every night (rule `ll-settlement-nightly`, 00:15 UTC) each merchant with something to settle is
  settled through the previous day by `SettlementMachine`: `ll-settlement-compute` works out the
  net per merchant account, `ll-settlement-post` posts it.
- The net of a merchant account is computed from its pending ledger account's entries of the
  settled transaction types (the list in `services/settlement_compute/handler.py`) posted up to
  the end of the day, less what earlier settlements moved. It is never taken from the balance.
- A merchant's settlement for a day is one ledger transaction over all its accounts, together
  with its idempotency record `{merchant_id}:settle-{through}`: all or nothing, at most once.
- `ll-settlement-post` writes the ledger itself and is the ledger's second registered writer
  (ADR-0005): the state machine must know within the step whether the settlement is in the
  ledger. Like the poster it writes through `common/ledger_write.py`.
- Every run publishes `SettlementCompleted` with the net per currency.

## Consequences

A new transaction type that changes what a merchant is owed must be added to the settled types,
or settlement will leave it on pending (or pay out money that is not the merchant's).
