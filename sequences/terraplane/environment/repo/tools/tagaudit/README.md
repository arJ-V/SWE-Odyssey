# tagaudit

Checks, across every stack at once, that the tags our resources will carry are the ones the catalog
says: the three cost and ownership tags from the context module and nothing written by hand
(ADR 0010), a data class of one of the four names on every store whose module takes one (ADR 0011),
and a `CODEOWNERS` line that gives each stack to its catalog owner (`docs/runbooks/reviews.md`).

```sh
tools/tagaudit/tagaudit.py                 # every check; FAIL lines exit 1
tools/tagaudit/tagaudit.py --only TA-011   # one check
tools/tagaudit/tagaudit.py --owners        # teams, their services, tiers and environments
tools/tagaudit/tagaudit.py --format json
```

`make tagaudit` runs the first form; the review pipeline runs it on every change
(`.github/workflows/verify.yml`).

## Why not just the policy gate

The gate judges tags in a plan (`TAG-001`, `TAG-002`, `DATA-001` in `policies/`), one stack at a
time, when that stack changes. A rule that arrives today therefore says nothing about a stack nobody
has planned since (ADR 0010, "Consequences"). tagaudit reads the code and the catalog instead: every
stack, in seconds, with no plan and no account. It finds the cause (a `tags` argument written by hand),
where the gate finds the effect (a tag on a planned resource).

## Checks

| Id | Level | What |
|---|---|---|
| `TA-001` | FAIL | a catalog entry's tier is not 0, 1 or 2 (ADR 0017) |
| `TA-002` | WARN | a catalog entry has no description (`docs/runbooks/catalog-changes.md`) |
| `TA-003` | WARN | a service lists an environment it has no stack in (a stack removed before its catalog line, rule 8 of the same runbook, or one not added yet) |
| `TA-010` | FAIL | a stack has no `modules/context` call, or calls it with `env` or `service` other than `var.env` and `var.service` |
| `TA-011` | FAIL | a module call's `tags` are not exactly the context module's `tags` output: a literal map, a `merge` with extra keys, another module's tags |
| `TA-012` | FAIL | a module call's `context` is not the stack's context module |
| `TA-020` | FAIL | a call to a module version that declares `data_class` passes no class (and the module has no default), a class that is not one of `public`, `internal`, `confidential`, `restricted`, or an expression that is not a literal or a `var.settings` value of the stack |
| `TA-021` | WARN | one store (service and module call) has different classes in different environments: a class is what the data can hold, which does not change with the environment |
| `TA-030` | WARN | `CODEOWNERS` gives a stack directory to a team other than its catalog owner, or there is no `CODEOWNERS` |
| `TA-031` | WARN | a team owns services in the catalog and nothing in `CODEOWNERS` |

Classes read from `var.settings.<name>` are looked up in the stack's `stack.yaml`. Which module
versions take a class is read from their `variables.tf`, so a new version that takes one is covered
without a change here. `CODEOWNERS` is read from `.github/`, the root or `docs/`, as GitHub does, with
GitHub's matching (gitignore patterns; the last matching line wins).

Findings are printed like the gate's (`FAIL <id> <path>[:<line>] [<block>]: <what>`); they say what is
wrong and where, not what to write.

## Rules

- **The fix for a tag is in the catalog or the context**, never a tag in a stack (ADR 0010). A team
  that wants a finer cost split asks for a service.
- **An owner change updates `CODEOWNERS` in the same review** (both teams approve it;
  `docs/runbooks/catalog-changes.md` rule 4). `TA-030` is how the review sees that it did.
- **WARN lines do not block a merge**; FAIL lines do, like the gate's.

## Tests

```sh
pytest tools/tagaudit          # or: make test
```

`tests/fixtures/repo/` is a small repository that passes every check; each test breaks one thing in a
copy. One test runs the audit on this repository and expects no FAIL.
