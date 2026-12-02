# claimsflow

Claims handling for Harbourline Mutual. A claim comes in through the API, runs through a state
machine (validation, fraud scoring, routing), is approved automatically, decided by an adjuster or
denied, is paid out through the bank, and the claimant is told. Everything runs on AWS: API
Gateway, Lambda, Step Functions, DynamoDB, SQS, SNS, EventBridge and S3.

## Layout

| Path | What it is |
|---|---|
| `bin/claimctl` | The repository's tool: `deploy`, `verify`, `build-machine`, `show-claim` |
| `deploy/` | `deploy.py` and one module per component in `deploy/components/` |
| `services/<name>/` | One directory per Lambda function (`handler.handler`) |
| `common/` | Code shared by every function |
| `model/` | Claim states, lines of business, API request models |
| `rules/` | Routing table, fraud bands, adjusters, workflow settings |
| `workflow/` | The state machine definition and the generator of its routing states |
| `iam/` | One role policy per function |
| `gate/` | `claimctl verify`: one module per house rule |
| `tools/` | Operator scripts: adjusters, claim submission, seed, simulators, failure drills |
| `docs/` | `architecture.md`, decision records in `adr/`, runbooks in `runbooks/` |

## Working here

```sh
bin/claimctl verify                       # house rules; must pass before a change ships
bin/claimctl deploy                       # everything (python3 deploy/deploy.py --all)
bin/claimctl deploy --component workflow  # one component (python3 deploy/deploy.py --component workflow)
python3 deploy/deploy.py --list           # components in deploy order
bin/claimctl show-claim CLM-OPEN-0001     # a claim with its tasks, payouts, audit trail, executions
python3 tools/submit_claim.py --policy POL-HOME-0005 --amount 420.00 --wait 30
```

Changes ship through `deploy/deploy.py`: it packages each function from this repository, so what
runs is what is committed. A function's package is its `services/<name>/` directory at the top
level plus the shared directories `common/`, `model/` and `rules/` under their own names.

The AWS endpoint, region and credentials come from the environment (`AWS_ENDPOINT_URL`,
`AWS_DEFAULT_REGION`, the shared credentials file). The operator identity can deploy and read
everything; it cannot write the claim, policy, review, payout, audit and bank ledger tables
directly. Those change only through the system's own functions.

Start with `docs/architecture.md`.
