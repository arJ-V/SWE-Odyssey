# costreport

The part of each team's AWS bill that does not depend on traffic, by owner, service and environment
(ADR 0010's three tags), and a count of everything each team owns whose price is usage alone. Finance
reads it with the invoice at each month's close; reviewers use `--plan-json` to see what a change adds
before it merges.

```sh
tools/costreport/costreport.py                          # every stack, from state, by owner
tools/costreport/costreport.py --by service --env prod --detail
tools/costreport/costreport.py --format json --out /tmp/cost-2026-12.json
tools/costreport/costreport.py --compare /tmp/cost-2026-11.json /tmp/cost-2026-12.json
bin/planectl plan prod/checkout --json-out /tmp/plans/prod-checkout.json
tools/costreport/costreport.py --plan-json /tmp/plans/prod-checkout.json
```

`make costreport` runs the first form.

## What it prices

`prices.yaml` holds us-east-1 list prices per month (730 hours), reviewed with finance in January and
July:

| Priced (fixed per month) | Usage-priced (counted, not estimated) |
|---|---|
| customer-managed KMS keys | buckets |
| provisioned DynamoDB capacity (read and write units) | queues, topics |
| advanced-tier SSM parameters | on-demand tables |
| CloudWatch alarms | functions, log groups, standard parameters |

Roles, policies, subscriptions and the parts of a bucket or a queue cost nothing by themselves and are
not listed. Storage, requests, transfer and duration are not estimated: the report reads no metric
and no bill, only what the stacks manage. The four objects the deploy components create
(`tp-tfstate`, `tp-tflock`, `tp-apply-journal`, `tp-deploy-events`) are added to a whole-account
report as service `bootstrap`, owner `team-platform` (ADR 0010); a report limited by `--env` or
`--stack` leaves them out.

## Inputs

- **State** (default), through `tools/inventory/statefiles.py`: the same stacks and state keys as
  `bin/planectl`, and only the attributes a price needs (billing mode and capacity of a table, tier of
  a parameter). `--state-dir` reads state files instead of `tp-tfstate`.
- **Plan JSON** (`--plan-json`), as `bin/planectl plan <stack> --json-out` or `plan --all
  --json-out-dir` writes it. For each change the report prices the object before and after, with the
  same attribute lists, and prints the change in fixed cost and the usage-priced objects created or
  destroyed. A replacement creates nothing new.
- **Two saved reports** (`--compare OLD NEW`, both `--format json`, grouped the same way): the owners
  (or services, or environments) whose fixed cost changed.

## Rules

- **Allocation is the catalog's.** The owner of a stack's objects is the owner in
  `catalog/services.yaml` at the revision you run from (ADR 0010); tags are not read. An owner change
  moves the whole service's line at once.
- **No cost tags.** A team that wants a finer split asks for a new service (ADR 0010); the report has
  no other grouping and will not get one.
- **Reports stay out of the repository** (`--out` refuses a path inside it;
  `docs/runbooks/planectl-commands.md`). Month-end reports go to finance's share, not to git.
- **Price changes are reviewed.** `prices.yaml` changes with team-finance's approval (`CODEOWNERS`).

## Tests

```sh
pytest tools/costreport          # or: make test
```

State documents come from `tools/inventory/tests/statekit.py`; plan changes are built in the tests.
