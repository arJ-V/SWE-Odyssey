# ledgerline

The payments ledger of the marketplace. Merchants capture card payments through an API; every
money movement becomes balanced double-entry ledger entries; statements and reconciliation are
built on those entries.

Everything runs in one AWS account (in development: the emulator at `$AWS_ENDPOINT_URL`).

## Layout

| Path | What it is |
|---|---|
| `bin/ledgerctl` | the command-line tool: `deploy`, `verify`, `post-test`, `show-account` |
| `deploy/` | `deploy.py` and one module per component in `deploy/components/` |
| `services/<name>/` | one directory per Lambda function |
| `common/` | library code shared by all functions and tools |
| `contracts/` | the registries and schemas the code is driven by: posting rules, currencies, the posting request, the event catalog |
| `gate/` | the verify gate: `engine.py`, its settings in `config.yaml`, one module per rule in `rules/` |
| `iam/` | one policy document per role |
| `seed/` | the sample merchants and their history |
| `tools/` | operator scripts |
| `tests/` | unit tests of the library code (`python3 -m unittest discover -s tests`) |
| `docs/` | `architecture.md`, `data-model.md`, `api.md`, decisions in `adr/`, procedures in `runbooks/` |

## Working on it

```sh
python3 deploy/deploy.py --list                  # the components, in deploy order
python3 deploy/deploy.py --all                   # deploy everything
python3 deploy/deploy.py --component posting     # deploy one component (repeatable)
bin/ledgerctl verify                             # the house rules; must pass before a change ships
bin/ledgerctl post-test                          # one synthetic capture through the API, waits until it is posted
bin/ledgerctl show-account kestrel-main          # balances and latest entries
```

Components are idempotent: they create what is missing and bring what exists in line with the
repository. A change is live when its component has been deployed; nothing is edited in the
account by hand.

A function's deployment package is its `services/<name>/` directory at the top level (handler
`handler.lambda_handler`) plus the shared directories `common/` and `contracts/` under their own
names. Functions have boto3 and the Python standard library, nothing else.

Start with `docs/architecture.md`. The decisions that shape the code are in `docs/adr/`; read
the one for the area you are changing before you change it.
