# Returned payouts

A rail sends back a payout it could not deliver: in a returns file days later, or at once as a
rejected line of its acknowledgement. `ll-payout-returns` records each one in `payout_returns`
(`services/payout_returns/returns.py`), and the next payout run of the merchant sends it again when
it may (`services/payouts/resend.py`).

```sh
bin/ledgerctl payout-returns list --open                 # ready or waiting, oldest first
bin/ledgerctl payout-returns show pay_...                # what came back, why, history, the payout's notes
bin/ledgerctl payout-returns ready pay_... --as finance-ops --reason "..."
bin/ledgerctl payout-returns close pay_... --as finance-ops --reason "..."
```

## What a return is in the books

- The payout was posted once: payable to `paidout` (the roles in `contracts/posting_rules.yaml`).
  `paidout` holds what was paid out and not yet confirmed by the rail; a returned payout's money is
  still there. **A return posts nothing and a payout sent again posts nothing**: it is a new line in
  a payment file, under a new payment reference (`rsd_...`), for the same money.
- The payout's two entries get a note through the maintenance path (ADR-0018, `annotate.py`): the
  rail, the day, the code and its meaning, the return's id. The note keeps what the entry said
  before.
- The GL export books a payout when it is posted (ADR-0014) and nothing for a return or a payout
  sent again. Treasury explains the bank account against the ledger with the open returns.

## Rules

- A return is keyed by the payment reference the rail returned. Reading a file again, or the same
  return arriving twice, records nothing new.
- **Status.** `ready` (the next run of the merchant sends it again), `waiting` (finance decides),
  `resent` (sent again: the row names the run and the new reference), `closed`.
- A code the rail retries (`action: resend`) is `ready` at once. Any other code waits. So does any
  return whose details do not agree with what we sent (`checks`: amount, account, currency, rail,
  returned outside the rail's returns window): finance reads it before money moves again.
- `ready` and `close` are finance's (`return_actions`), each with a reason in plain words: what
  the merchant confirmed, or what happens to the money instead. The reason stays in the return's
  history.
- A run sends a return again only for a merchant it pays: active, **no active payout hold**
  (ADR-0011, decided before anything is planned for the merchant), and only while the merchant
  account's pending balance is not negative (`resend_waiting: pending_negative` in the run's answer).
  A hold stops returned money exactly as it stops payable money.
- A return goes out with one run only (a conditional write on its row); the same run asked for
  again sends it under the same reference.
- A payout sent again and returned again is a new return (`return_id` = the `rsd_...` reference,
  `resend_of` = the earlier return). Two returns of the same money: talk to the merchant before
  marking the second one ready.
