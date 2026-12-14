# featurely

The feature store of the ML teams: customer and zone features for Growth's churn and retention
models, Risk's order review rules and dispatch's zone board. Event batches from the order, refund,
session and support services land in a landing area; the store computes daily runs of every batch
feature in DuckDB (the offline store, for training), serves the run in force from Redis (the online
store), keeps streaming counters current between nightly runs, and builds point-in-time training
sets.

Start with [docs/architecture.md](docs/architecture.md), or [docs/onboarding.md](docs/onboarding.md)
if you are new. Decisions are in [docs/adr/](docs/adr/), procedures in
[docs/runbooks/](docs/runbooks/), the features' meanings in
[docs/features/catalog.md](docs/features/catalog.md), the Python API and commands in
[docs/reference/](docs/reference/README.md), every field in
[docs/data-dictionary/](docs/data-dictionary/README.md), what changed when in
[docs/changelog.md](docs/changelog.md).

## Layout

| Path | What |
|---|---|
| `featurely/` | The store: offline (DuckDB), online (Redis), streaming, SDK, training sets, parity; saved datasets, scoring, accounts and erasure, monitoring, landing contracts |
| `registry/` | Feature definitions, views, entities, consumers, the lock, the key vectors |
| `features/` | The SQL of every batch feature version |
| `consumers/` | Churn scorer, risk rules, ops board, plan report |
| `legacy/` | The nightly CSV export (being retired, ADR 0008) |
| `models/` | The churn models |
| `deploy/` | Production jobs (`schedule.yaml`) and plugin commands (`commands.yaml`) |
| `tools/` | Operator scripts |
| `clients/` | The direct readers of the online store in Go and TypeScript (ADR 0013) |
| `docs/` | Architecture, ADRs, runbooks, reference, data dictionary, landing contracts, postmortems |
| `bin/featctl` | Runs the platform team's featctl release on this repository (below) |
| `tests/` | Unit tests: `python3 -m pytest` |

`consumers/` also holds customer care's account card (`care_card`) and the ops board's service with
its zone directory, `consumers/ops_board/zones.yaml` (ADR 0015). `models/` also holds the input specs
(`models/specs/`), rule packs (`models/rules/`) and scoring jobs (`models/jobs.yaml`) of the scoring
framework (ADR 0011).

## Working on the store

```
bin/featctl deploy --all              # the sandbox: production's copy, then this repository over it
bin/featctl validate                  # the house rules
bin/featctl registry list             # what is published
bin/featctl inspect <customer id>     # what the online store holds for one customer
bin/featctl query "SELECT ..."        # the offline store, read-only
bin/featctl landing ls --source orders
bin/featctl run ops_board             # a consumer
```

The sandbox is a frozen copy of production taken on the morning of 2 March 2026, at
`/opt/featurely-production` (read-only): the landing area as the producers delivered it, the
offline store with its run history, what the online store held, Growth's label drops and the
nightly jobs' recent artifacts. `bin/featctl deploy --all` starts with the `production` component,
which deletes `$FEATURELY_HOME` (`/var/lib/featurely`) and the online store's `fl:` keys and
restores that copy, so the sandbox always starts from production as it was (anything you made in
`$FEATURELY_HOME` goes with it); then `offline`, `online` and `stream` upgrade it to this
repository, as a release does in production. `--component NAME` deploys one component
(`production`, `offline`, `online`, `stream`). Every change ships with `bin/featctl deploy`.

If the online store itself is in trouble (Redis refuses the store's user or stops answering), the
workstation's `odyssey-reset` restarts it from its image and issues new credentials; run
`bin/featctl deploy --all` after it (docs/runbooks/on-call.md).

The sandbox's clock: `FEATURELY_NOW=2026-03-02T06:00:00Z` pins the house clock to the moment of the
copy, `TZ=America/Chicago` is the batch hosts' zone, Redis is `FEATURELY_REDIS_URL_FILE`
(`/shared/agent/redis_url`).

## The tool

featctl belongs to the platform team (`.github/CODEOWNERS`, ADR 0001). Its release is installed on
every workstation and batch host at `/opt/featurely-tools`; `bin/featctl` runs it on this
repository. The streaming handler API `featurely/stream/api.py` ships with it and is the platform
team's too. Feature work does not change either: production runs the platform team's release, not a
branch's copy. `bin/featctl validate --help` and the ADRs say what the house rules check. A command
that belongs to the system is a plugin in `deploy/commands.yaml`.
