# Runbook: planectl's report commands

`planectl` plans, checks and applies stacks (`docs/runbooks/apply.md`). Six more commands report on
the repository and the account and change neither. They live in `planectl/commands/`, one module per
command, and `bin/planectl <command> --help` prints the module's full description.

| Command | Reads | Answers |
|---|---|---|
| `env diff <a> <b>` | repository | which services' stack code differs between two environments, and how their `stack.yaml` differs |
| `graph` | repository | the apply order, which stacks read which outputs of which other stacks, state objects shared by stacks, module versions and their callers |
| `waivers expiring` | repository (and saved plans) | which waivers have lapsed or are about to, and which no longer match anything planned |
| `inventory` | state objects and the account | what each state object holds, and whether each of those objects exists |
| `drift` | state objects, the account, a plan | which managed attributes run with values other than the code's |
| `keys report` | state objects and the account | the keys and aliases our state holds, which key each bucket in state runs on, which roles our state lets use a key |

## Rules

- **Reports stay out of the repository.** The repository describes what we intend to run. A report of
  the account is a picture of what happens to run on the day it was taken: values as they run, key ids.
  Committed, it would be read as intent by the next person. The commands print to stdout, and `--json-out FILE` refuses a path inside the repository;
  write reports under `/tmp` or `~/.cache/planectl/`. The same goes for pasting a report into a doc or
  a test fixture.
- **A report is not a change.** None of these commands writes state, applies a plan or touches a live
  resource. What a report finds is fixed the usual ways: a code change and an apply, a migration
  (`docs/runbooks/state-operations.md`), or a waiver change in review (`docs/runbooks/waivers.md`).
- **State objects are planectl's.** Every command that reads a stack's state finds it with
  `planectl/backend.py`'s `state_key`, the function `plan` and `apply` use. Whatever planectl decides
  about a stack's state object (ADR 0004) holds for these commands too: a stack whose state key planectl
  refuses is listed as refused, its state is not read, and the command exits 1. Do not read a state
  object by a key you computed yourself; `bin/planectl tf <stack> -- state pull` reads it the same way.
- **The commands that read the account need its credentials**, the same ones `plan` uses. Without them
  they fail; they never fall back to the repository and report "nothing found".
- **Static commands give the same answer anywhere.** `env diff`, `graph` and `waivers expiring` read
  only the repository (and plan JSON you saved), like `bin/planectl verify --static`.

## env diff

`bin/planectl env diff <a> <b>` compares, for every service with a stack in either environment, the
stack's code (every `*.tf` file and `.terraform.lock.hcl`, byte for byte) and its `stack.yaml` (settings
by name, `after` without the environment, `state_key`). A service with different code exits 1; a service
present in only one environment is listed but does not fail. `--diff` adds a unified diff of each
differing file. Code that is meant to be the same in two environments takes everything that must differ
from `var.env` and `var.settings` (`docs/conventions/naming.md`, ADR 0004), so `env diff` is how a
reviewer checks it.

## graph

`bin/planectl graph` lists every stack with its place in the apply order, its state object and the
outputs it reads through `modules/remote/v1.0`. It warns about a read of an output the other stack does
not declare (which only fails when the reader is planned) and about a read of a stack not listed under
`after` (also an `H4-state-layout` failure). Before changing or removing a stack's outputs, run
`bin/planectl graph --readers <env>/<service>`: every reader, the outputs each uses and the file and line
of the read, and the outputs nobody reads. `--modules` lists every published module version, its status
in `modules/registry.lock` and the stacks that call it directly or through another module; `--dot`
prints the read graph for Graphviz.

## waivers expiring

A waiver may carry `expires: YYYY-MM-DD`. The no-destroy gate does not read it (an expired waiver still
matches), so this report does: each waiver is `expired`, `expiring` (within `--within` days, default 30),
`current`, `no expiry date` or `unreadable date`, and the command exits 1 while any waiver has expired.
With `--plan-json-dir DIR` (from `bin/planectl plan --all --json-out-dir DIR`) it also says whether the
current plan still has the change each waiver covers. A waiver the plans no longer use has outlived its
cause and is retired in the change that removed the cause (`docs/runbooks/waivers.md`).

## inventory

`bin/planectl inventory` reads every state object and, for each, lists the queues, tables, topics,
subscriptions, parameters, keys, aliases, buckets, roles and role inline policies its resources stand
for: `live`, `MISSING` (in state, not in the account) or `not listed` (a region not looked in; `--region`
adds one), and `also in <key>` when another state object holds the same object. It is a state
inventory: objects no state object holds are not listed. `--env` and `--stack` limit it.

## drift

`bin/planectl drift [<stack> ...]` plans each stack against its own state object, as
`tofu plan -refresh-only` would compare it, and prints one `DRIFT` line for every attribute of a resource
the plan would update in place: the value that runs and the value the code sets. Attributes a module
ignores are not compared. Resources the plan would create, destroy or replace are counted, not compared;
`bin/planectl plan <stack>` shows them. The plan is not saved. Exit code 2 when an attribute differs.

## keys report

`bin/planectl keys report` starts from state: the keys and aliases our state objects hold, the keys
those aliases and the buckets in state point at (state, rotation, tags), the default encryption every
bucket in state runs with, and the roles whose inline policies in state allow a `kms:` action. `NOTE`
lines point out an alias or a bucket whose key carries another environment's `env` tag, a key pending
deletion that something still names and a key with rotation off. Keys, aliases and grants that no state
object holds are not seen here.

## Tests

`tests/planectl/` covers every command against a small fixture repository, fake state objects and a
fake account (`tests/planectl/planectl_testkit.py`); nothing calls AWS or OpenTofu. Run
`pytest -p no:cacheprovider tests/planectl` from the repository root after changing `planectl/commands/`.
