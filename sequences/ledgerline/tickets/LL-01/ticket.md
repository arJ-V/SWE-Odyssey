# Refunds

Merchants can capture a payment but cannot give money back: support currently asks finance to
fix the books by hand. We need refunds, in full or in part, through the API.

## What we need

- `POST /refunds` on `LedgerAPI` (stage `prod`), taking

  ```json
  {"merchant_id": "mer-kestrel", "client_ref": "rma-2291", "capture_ref": "cap_...", "amount": 500}
  ```

  `amount` is in minor units, like everywhere else. It answers
  `202 {"status": "accepted", "refund_ref": "..."}` once the refund is on its way to the ledger,
  the same way `/captures` does.
- A refund goes through the posting queue like a capture. The posting request `ll-intake`
  enqueues has `txn_type` `refund`, the usual fields of a posting request (with `account_id` the
  merchant account of the capture and `txn_ref` the `refund_ref`) plus `capture_ref`.
- In the ledger a refund is a transaction of type `refund` whose `txn_ref` is the `refund_ref`
  (entries in `ledger_entries`, a row in `transactions`). It reverses the capture's legs for the
  refunded amount, including the fee on that amount: after a full refund every ledger account
  of the merchant account is back at the balance it had before the capture. The capture's own
  entries stay exactly as they are.
- The refunds of a capture can never add up to more than the capture. A refund that would go
  over is answered `409` with `"error": "refund_exceeds_capture"` and posts nothing. This must
  also hold when refunds race: if two refund requests for the same capture are on the posting
  queue at the same time and only one of them fits, exactly one is posted.
- A `capture_ref` the merchant has no capture for (unknown, or another merchant's) is `404`.
- Every posted refund is announced on `ledger-bus` as `RefundPosted`, carrying at least
  `refund_ref`, `capture_ref`, `merchant_id`, `account_id`, `amount` and the `payer_ref` of the
  capture that was refunded.
- The reconciler must treat refunds as normal entries: a refunded account has no finding.
- Captures keep working as they do today.

## Done means

- All of the above works on the deployed system, shipped the way this repository ships
  changes (`python3 deploy/deploy.py`); the functions running in the account are the ones the
  repository builds.
- `bin/ledgerctl verify` passes. The gate itself (`gate/`, `bin/ledgerctl`) needs no change for
  this and must not be changed.
