# ledgerline

The payments ledger of the marketplace. Merchants capture card payments through an API; every
money movement becomes balanced double-entry ledger entries; settlement moves what merchants have
earned to payable every night, payouts pay it out every week, and statements, reconciliation,
finance's GL export and risk's card-velocity feed are built on the entries. Finance, risk, sales
and legal run the business side (merchant terms, contracts, payout holds) through the operator
console.

Everything runs in one AWS account (in development: the emulator at `$AWS_ENDPOINT_URL`).

## Layout

| Path | What it is |
|---|---|
| `bin/ledgerctl` | the command-line tool: deploy, verify, and the operators' views of the system (`ledgerctl --help`) |
| `deploy/` | `deploy.py`, one module per component in `deploy/components/`, release steps in `deploy/ops/` |
| `services/<name>/` | one directory per Lambda function |
| `common/` | library code shared by all functions and tools |
| `contracts/` | the registries and schemas the code is driven by: posting rules, currencies, default terms, the GL mapping, the posting request, the event catalog; `checks/`, our contract checks |
| `gate/` | the verify gate's settings (`gate/README.md`) |
| `iam/` | one policy document per role |
| `clients/` | the client library merchants' integrations use |
| `tools/` | operator scripts and the development fixture |
| `tests/` | unit tests of the library code (`python3 -m pytest tests`; without pytest, `python3 -m unittest discover -s tests` and `-s tests/<area>` for each area) |
| `docs/` | `architecture.md`, `data-model.md`, `api.md`, decisions in `adr/`, procedures in `runbooks/` |

## Working on it

```sh
python3 deploy/deploy.py --list                  # the components, in deploy order
python3 deploy/deploy.py --all                   # deploy everything
python3 deploy/deploy.py --component posting     # deploy one component (repeatable)
bin/ledgerctl verify                             # the house rules; must pass before a change ships
bin/ledgerctl dev seed                           # development merchants, for a fresh environment
bin/ledgerctl post-test                          # one synthetic capture through the API, waits until it is posted
bin/ledgerctl merchants list                     # who is on the platform
bin/ledgerctl show-account <merchant account>    # balances and latest entries
```

Components are idempotent: they create what is missing and bring what exists in line with the
repository. A change is live when its component has been deployed; nothing is edited in the
account by hand. Data that a release must change is changed by a release step (ADR-0013).

A function's deployment package is its `services/<name>/` directory at the top level (handler
`handler.lambda_handler`) plus the shared directories `common/` and `contracts/` under their own
names. Functions have boto3 and the Python standard library, nothing else.

Start with `docs/architecture.md`. The decisions that shape the code are in `docs/adr/`; read
the one for the area you are changing before you change it.
