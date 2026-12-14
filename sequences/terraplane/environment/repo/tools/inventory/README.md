# inventory

The platform's asset register: every object the stacks in this repository manage, read from their
state objects, with the owning team and tier from `catalog/services.yaml`. Security's quarterly asset
review and finance's ownership report both start from it.

```sh
tools/inventory/inventory.py                         # every stack, a text table
tools/inventory/inventory.py --env prod --format csv --out /tmp/prod-assets.csv
tools/inventory/inventory.py --summary owner         # objects per team and kind
tools/inventory/inventory.py --stack prod/payments --every-type
tools/inventory/inventory.py --state-dir ~/pulled    # state files instead of tp-tfstate
```

`make inventory` runs the first form.

## What it reads

- **The stacks and their state objects**, through planectl: `planectl.stacks.discover` for the stacks
  in apply order and `planectl.backend.state_key` for the object each one uses. The tool never
  computes a key of its own, so it reads exactly what `plan` and `apply` read. A stack planectl refuses
  a key for is printed as `refused:` with planectl's message, its state is not read, and the exit code
  is 1. Two stacks on one state object are listed once, under the stack whose own key it is, with a
  `shared state:` note.
- **State documents**, from `tp-tfstate` (read-only; the workstation's credentials) or from a directory
  laid out by key (`--state-dir`; `<dir>/<env>/<service>/terraform.tfstate`). Nothing else in the
  account is called. To compare state with the account, use `bin/planectl inventory`.
- **A short list of attributes per resource type** (`FIELDS` in `statefiles.py`): names, ARNs and
  what `costreport` and `access-review` need. Everything else a state object records is dropped when
  it is read.

## Output

One row per object: `env service owner tier kind name address`, sorted. Kinds are `bucket`, `queue`,
`topic`, `subscription` (named `<topic> -> <endpoint>`), `table`, `role`, `role-policy`
(`<role>:<policy>`), `policy`, `parameter`, `key`, `alias`, `function`, `log-group` and `alarm`.
The parts of an object (a bucket's versioning or encryption, a queue's policy) are counted with it;
`--every-type` lists them too, by resource type. `--format csv` adds the state key; `--format json`
also lists the state objects read. `--summary owner|service|env|kind` prints counts instead of rows.

## Rules

- **Reports stay out of the repository.** `--out` refuses a path inside it
  (`docs/runbooks/planectl-commands.md`, `docs/runbooks/reviews.md` rule 10). A register is a snapshot
  of one day; the repository describes what we intend to run.
- **Owner is the catalog's.** The tool takes `owner` and `tier` from `catalog/services.yaml` at the
  revision you run it from, not from tags (ADR 0010).
- **The register lists what state holds.** An object no stack manages is not in it.

## Code and tests

| File | What |
|---|---|
| `inventory.py` | The command |
| `statefiles.py` | Stack selection, state objects, the attribute lists, `--out`; shared with `tools/costreport` and `tools/access-review` |
| `tests/statekit.py` | State documents for the tools' tests, built the way OpenTofu writes them |
| `tests/fixtures/repo/` | A three-service catalog and its stacks' `stack.yaml` |

```sh
pytest tools/inventory            # or: make test
```

The tests never call AWS. They read state from `--state-dir` and replace `backend.state_key` to
simulate a shared or a refused state object.
