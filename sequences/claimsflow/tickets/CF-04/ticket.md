# Claims paid twice and payouts stuck behind one bad claim

Two findings from Finance, both in payouts.

**Claims paid twice.** The bank's ledger shows two transfers for some claims. It always happens
when the bank is slow: it executes the transfer but does not answer in time, and a while later
the same claim is paid again.

**One policy's payouts stuck for days.** A claim was to be paid to an account that had been
closed. Its payout fails every time, for good, and every other payout of that policy has been
waiting behind it since.

## What we need

**Exactly once.** A claim's payout moves money once, however many times its message is
delivered and whatever happens in between. In particular, when the bank executes a transfer and
then hangs, the payout is still completed, within a minute, and the bank has moved the money
once: one row in `bank_transfers` for the claim, one `paid` row in `payouts` that carries that
transfer's id, the policy's paid total raised once, the claim `paid` once. A message for a claim
that is already paid changes nothing.

**Failing payouts get out of the way.** A payout that fails is tried three times. After the third
attempt its message is moved to `payouts-dlq.fifo`, unchanged and still in its policy's message
group, and the policy's other payouts go on: with three payouts queued on one policy and the
first one failing for good, the other two are paid within 90 seconds. The failed payout's row in
`payouts` says `status: failed` and `failure_reason: account_closed` (the bank's reason), so
that operators can see what happened. The claim stays `approved`.

**Timing.** A message must not be handed out again while `cf-payout` may still be working on
it, and a failed payout is tried again within 30 seconds.

**Redrive.** `python3 tools/redrive_payouts.py` puts the payouts on `payouts-dlq.fifo` back on
`payouts.fifo` (exit code 0). After the account has been repaired, a redriven payout is paid,
once, and its row becomes `paid`. Running the tool again, or redriving a payout that had in fact
gone through, must not pay anything twice.

## Shipping

- The bank is not ours: `common/bank.py` stays as it is. `tools/sim.py bank ...` makes an
  account hang, answer slowly or refuse.
- `bin/claimctl verify` passes, without changes to the gate (`gate/`, `bin/claimctl`).
- Queue and function settings are made by the `payout` component; everything goes out through
  `deploy/deploy.py`, and `cf-payout` runs the code in this repository.
