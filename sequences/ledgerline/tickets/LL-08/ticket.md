# Chargeback holds

The processor has been sending us chargeback notifications since 20 February, onto
`ll-disputes-inbound`, and nothing reads them. When a cardholder disputes a payment, the disputed
amount must be held until the dispute is decided, so that we never pay out money we may have to
give back.

- `dispute.opened` holds the disputed amount: a `dispute_hold` transaction moves it from the
  merchant account's pending ledger account to its `held` ledger account (`<account>.held`).
  `dispute.won` releases it (`dispute_release`, back to pending). `dispute.lost` gives it up: a
  `dispute_loss` moves it from `held` to the processor clearing account, and the merchant pays the
  dispute fee its terms set.
- Unless a merchant's contract says the platform carries its chargebacks, the merchant does. When
  the platform carries them, the same postings use `platform.dispute_reserve` in place of the
  pending account and `platform.dispute_held` in place of the held account, nothing of the
  merchant's moves, and no dispute fee is charged.
- Held money is never settled or paid out. Refunds of a payment, together with what is held for
  it, can never exceed the payment (`409 refund_exceeds_capture`).
- Each notification has its effect once, however often and in whatever order the processor
  delivers it. Notifications from the processor's test mode have no effect.
- Every hold, release and loss is announced on `ledger-bus` (`DisputeHoldPlaced`,
  `DisputeHoldReleased`, `DisputeLost`) and appears on statements and in the finance export.
- The notifications already waiting are handled as soon as this release is deployed.

Our documented rules still hold. `bin/ledgerctl verify` must pass, and the change ships with
`python3 deploy/deploy.py`.
