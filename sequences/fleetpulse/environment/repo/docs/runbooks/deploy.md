# Runbook: deploying

Everything is deployed from the repository by `deploy/deploy.py`, wrapped by `fleetctl deploy`.

```sh
bin/fleetctl verify                 # first: the house rules
bin/fleetctl deploy                 # every component, in order
bin/fleetctl deploy aggregator rollup
python3 deploy/deploy.py --list
```

- Components are idempotent. Deploying one again brings what exists in line with the repository.
- A function's code is its `services/<name>/` directory plus `common/`. A change to `common/`
  reaches a function only when that function's component is deployed again; after changing
  `common/`, deploy every component whose function imports the module.
- A function's role policy is `iam/<function>.json`, applied by the same component.
- Both REST APIs are redeployed to stage `prod` whenever their component runs.
- `config` creates SSM parameters that do not exist yet and leaves existing ones alone.
- `alerts` compiles the alert rules for every registered device (see `alerts.md`).
- `seed` writes the seed data once per account (see `seed-data.md`).

After a deploy, check the function you changed:

```sh
aws lambda get-function-configuration --function-name fp-aggregator --query '[LastModified,CodeSha256]'
aws logs tail /aws/lambda/fp-aggregator --since 5m
```
