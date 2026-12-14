# ADR-0016: The risk feed

Status: accepted (2025-10)

## Decision

- Risk watches card velocity: many payments with one card across merchants in a short time.
  `ll-risk-feed` counts every captured payment per payer and hour in `risk_signals` (payments,
  amount, merchants), from `EntryPosted` on `ledger-bus`.
- The feed needs to tell payments of one card apart from payments of another. It does not need
  to know who the payer is.
- Windows expire after 14 days.

## Consequences

Whatever identifies the payer on `EntryPosted` is what risk counts by.
