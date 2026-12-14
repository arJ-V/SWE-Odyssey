# access-review

The grants this repository makes, role by role, read from the stacks' state objects: who may assume
each house role, and what each of its inline policies allows on which objects, with the owning team
of every object. It is the input to the half-yearly access review that team-security runs with each
owning team, and a quick answer to "who can touch this table?" during a change review.

```sh
tools/access-review/access_review.py                          # every role and grant
tools/access-review/access_review.py --env prod --findings    # only the findings and notes
tools/access-review/access_review.py --resource tp-prod-payments-ledger
tools/access-review/access_review.py --resource 'tp-*-media-assets-*' --format json --out /tmp/assets.json
tools/access-review/access_review.py --state-dir ~/pulled     # state files instead of tp-tfstate
```

`make access-review` runs the second form for every environment.

## What it reads

State objects, through `tools/inventory/statefiles.py` (the same selection and state keys as
`bin/planectl`; a stack planectl refuses is reported, not read). From each object it takes:

- every `aws_iam_role`: its name and trust policy (`assume_role_policy`);
- every `aws_iam_role_policy`: the policy document the stack declared for that role, statement by
  statement;
- every `aws_iam_role_policy_attachment` (house roles have none; ADR 0018).

That is the scope of the review: the grants the stacks in this repository declare, as their last
apply recorded them. It does not call IAM. Resource policies (bucket, queue and topic policies, key
policies) are not part of it.

## Findings

| Id | Level | When |
|---|---|---|
| `AR-001` | FAIL | an action on resource `*`, except the actions AWS grants only on `*` (`STAR_ONLY`) |
| `AR-002` | FAIL | a wildcard over object names (`table/tp-prod-*`, `table/*`); an object prefix (`<bucket>/<prefix>/*`, a parameter path's `/*`, a table's `index/*`, a task definition's revisions) is a named object |
| `AR-003` | FAIL | an object of another environment (ADR 0018: "No role is granted another environment's objects") |
| `AR-004` | FAIL | a trust policy that allows anything but AWS service principals |
| `AR-005` | FAIL | a managed policy attached to a house role ("inline policies only") |
| `AR-006` | FAIL | `iam:PassRole` on anything but one named role of the role's own environment |
| `AR-007` | FAIL | a wildcard in an action name (`dynamodb:Get*`, `s3:*`; `docs/runbooks/iam-grants.md` rule 2) |
| `AR-101` | NOTE | a grant on another service's object: its owner approves it (ADR 0018, `docs/runbooks/iam-grants.md`) |
| `AR-102` | NOTE | a delete action: the review confirms the job deletes |

The owner of an object comes from its name (`tp-<env>-<service>-...`, `/tp/<env>/<service>/...`,
`alias/tp-<env>-...`, `/aws/lambda/tp-<env>-...`), the service matched against `catalog/services.yaml`
(longest name first, so `billing-export` is not `billing`), and the team from the catalog. Names that
are not house names (an AWS managed key, an SES identity) have no owner and are listed only.

The policy gate already refuses some of these on every plan (`IAM-001`, `IAM-002`, `IAM-003`); the
review finds what the gate cannot: a grant made before a rule existed, a cross-service grant nobody
approved, a write that should be a read.

Exit code: 1 when there is a FAIL finding or a refused stack, else 0. With `--resource` the exit code
ignores findings.

## Rules

- **Reports stay out of the repository** (`--out` refuses a path inside it;
  `docs/runbooks/planectl-commands.md`). A review's output is attached to the review ticket, not
  committed.
- **A finding is fixed in the stack that declares the role** (ADR 0018), through a reviewed change
  like any other (`docs/runbooks/iam-grants.md`).

## Tests

```sh
pytest tools/access-review          # or: make test
```

State documents come from `tools/inventory/tests/statekit.py`; the tests check that no report
prints an attribute the state reader drops.
