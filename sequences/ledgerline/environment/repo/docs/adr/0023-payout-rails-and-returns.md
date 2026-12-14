# ADR-0023: Payout rails, schedules and returns

Status: accepted (2025-10)

## Context

Payouts went out weekly by one bank file. Merchants on the platform wallet, merchants paid daily
and payouts the bank sent back were handled by hand.

## Decision

- Rails, schedules and return reasons are a registry, `contracts/payout_rails.yaml`. A merchant's
  terms name its rail and schedule; a rail that cannot take a currency falls back as the registry
  says (`services/payouts/rails.py`).
- A scheduled run has an id made from its schedule and day (`services/payouts/schedules.py`), so a
  run asked for again asks under the same identities.
- What a rail sends back (acknowledgements, returns) is read by `ll-payout-returns` from
  `ll-bank-inbound` and recorded in `payout_returns` and `payout_recon`.
- A return posts nothing. The money stays in `paidout`; the payout's entries get a note through the
  maintenance path (ADR-0018). Its reason decides what happens next: sent again with the merchant's
  next run, after the merchant's action, or after finance's review. Only finance-ops decides.
- A resend pays out the returned amount only, never payable, and never for a merchant with an active
  payout hold (ADR-0011).

## Consequences

A payout is final in the ledger when it is posted. Whether the rail accepted it is in
`payout_recon`; how a returned one ended is in `payout_returns`.
