# ADR 0004: A payout has an identity, and the identity is what makes it safe to repeat

Status: accepted

## Context

Payouts travel on a queue, and queues deliver at least once. The bank moves money every time it is
asked. Between the two there has to be something that recognises "I have seen this one".

## Decision

- A payout is identified by `<claim_id>:<payout_seq>` (`common/payouts.py`). A claim's first payout
  is `:1`.
- The identity is the key of the payout's row in the `payouts` table and travels in the message
  body. Messages go to `payouts.fifo` through `payouts.enqueue()` only, with the policy id as
  message group, so that one policy's payouts are handled one at a time and in order.
- `cf-payout` records the identity in `payouts` before it calls the bank and treats a repeat of an
  identity it has already recorded as done.
- A payout that keeps failing is moved to the dead-letter queue after three receives, so that it
  does not hold up the rest of its policy's payouts for ever.

## Consequences

- `claimctl verify` (`H4-payout-queue`) fails when anything but `common/payouts.py` sends to the
  payout queue.
- The bank accepts an idempotency key with a transfer (`common/bank.py`).
