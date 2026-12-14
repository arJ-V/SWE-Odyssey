# Payout rails

A rail is how a payout leaves us. Two are in use: `bank` (credit transfers through our bank, a
fixed-width file per run) and `platform_wallet` (credits to the merchant's balance in the platform
wallet, an XML batch per run). Each is described in `contracts/payout_rails.yaml`: the payment file,
the currencies it takes, the rail that takes what it cannot, its processing days and cut-off, how
soon it acknowledges a file and how long a return can still come back.

## Rules

- The rail of a merchant is `payout_rail` in its terms; without one, `default_rail`.
- A rail that does not take the payout's currency hands it to its `fallback`. A payout no rail in
  the chain takes is not sent, and the run says why. Routing is decided per run: a merchant whose
  terms change rails is paid by the new rail from its next run on, and so are its returned payouts
  sent again (`payouts-returns.md`).
- A rail named in terms but not listed in the registry is passed through as named; no payment file
  carries it. `ledgerctl payout-schedule check` lists such terms. Correct the terms before the next run.
- Payment files are `runs/<run id>/<payment_file>` in `s3://ll-payout-files/`, written by
  `services/payouts/files.py`; what the rails send back is read by `ll-payout-returns`
  (`payouts-bank-files.md`). A new rail needs both: a writer in `files.py` and a reader in
  `services/payout_returns/inbound.py`, then its registry entry.
- Every amount in a payment file, an acknowledgement or a returns file is converted with
  `common/money.py` (ADR-0002), in the currency of its line.
- Reason codes the rails send back are in `return_reasons`, each with what we do about it
  (`resend`, `merchant_action`, `finance_review`). A code a rail sends that is not listed is treated
  as `finance_review`; add it to the registry with the rail's own wording once finance has decided
  what it means for us.
