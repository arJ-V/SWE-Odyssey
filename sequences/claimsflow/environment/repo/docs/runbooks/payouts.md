# Payouts

An approved claim's payout is a message on `payouts.fifo`:

```json
{"payout_id": "CLM-OPEN-0003:1", "claim_id": "CLM-OPEN-0003", "payout_seq": 1,
 "policy_id": "POL-HOME-0009", "amount": "880"}
```

The message group is the policy id. `cf-payout` takes one message at a time, asks the bank to
transfer the amount to the policy's `bank_account` (or to the claim's own `payout_account`, when
the claimant gave one), writes the payout row and the policy's paid
total, and moves the claim to `paid`.

Looking at it:

```sh
bin/claimctl show-claim CLM-OPEN-0003                 # payouts and state of one claim
python3 tools/sim.py bank transfers --reference CLM-OPEN-0003   # what the bank actually moved
aws sqs get-queue-attributes --queue-url "$(aws sqs get-queue-url --queue-name payouts.fifo --output text)" --attribute-names All
aws logs tail /aws/lambda/cf-payout --since 10m
```

Payouts that fail for good are meant to end up on the dead-letter queue `payouts-dlq` after three
receives, where the operations team picks them up.

The bank is simulated; `runbooks/simulators.md` says how to make an account slow, hang or refuse.
