# ADR-0011: Payout holds

Status: accepted (2025-08)

## Context

Finance and risk regularly need to stop paying a merchant: a bank account being changed, a
settlement file that does not add up, a fraud review. They used to ask an engineer to comment the
merchant out of the payout job.

## Decision

- A payout hold is a row in `payout_holds`: the merchant, the team that placed it (`placed_by`),
  when, the case it belongs to (`case`: whatever the team tracks it by, a finance ticket, an
  incident, a risk review) and the reason, in the words of whoever placed it. `active` is true
  until the hold is lifted.
- Holds are placed, restated and lifted through the console (`bin/ledgerctl holds ...`). Each
  change is appended to the hold's `history` and to `console_audit`.
- The payout run (`ll-payouts`, docs/runbooks/payouts.md) pays nothing to a merchant that has an
  active hold, whatever its other accounts look like. A merchant can have several holds; it is
  paid again when none is active.
- Holds stop payouts only. Captures, settlement and statements carry on.

## Consequences

The team that placed a hold is the one that knows when it can go; the reason must say so in
plain words. Holds are not deleted: a lifted hold stays with its history.
