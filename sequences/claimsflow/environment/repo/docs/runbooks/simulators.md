# The simulators: fraud vendor and bank

Two outside parties are simulated inside the system. Their code is in `common/fraud_vendor.py` and
`common/bank.py`; it stands for systems we do not own, so we do not change it. Their behaviour is
set per policy or per bank account with `tools/sim.py`.

## Fraud vendor

The vendor scores the policy holder. A policy with no planted risk gets a low score derived from
its id; plant one with

```sh
python3 tools/sim.py fraud set POL-HOME-0005 0.42
python3 tools/sim.py fraud clear POL-HOME-0005
```

The risk is a number from 0 to 1. The vendor's first API (`score`) returns it as it is; its second
API (`score_v2`) returns the same risk as an integer from 0 to 1000.

## Bank

`bank.transfer(account, amount, reference, idempotency_key=None)` writes one row to the bank's
ledger (`bank_transfers`) per transfer it executes, then answers. With an idempotency key the bank
executes a transfer once and answers repeats with the original. The answer normally takes 1.2
seconds.

```sh
python3 tools/sim.py bank latency ACC-482113 8000        # this account's answers take 8 s
python3 tools/sim.py bank hang ACC-482113 --calls 1 --seconds 60   # the next call executes, then hangs for 60 s
python3 tools/sim.py bank close ACC-482113               # every transfer is refused: BankRejected("account_closed")
python3 tools/sim.py bank open ACC-482113
python3 tools/sim.py bank show ACC-482113
python3 tools/sim.py bank transfers --reference CLM-OPEN-0003
```

A policy's account is the `bank_account` on its row in `policies`; a claim submitted with a
`payout_account` is paid to that account instead.

## Test policies

`python3 tools/seed.py policy POL-HOME-9001 --line home --limit annual_limit=500` adds a policy
with the limits you give it (it must name every limit of its line).
