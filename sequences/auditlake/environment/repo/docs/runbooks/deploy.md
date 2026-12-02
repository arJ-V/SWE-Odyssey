# Runbook: deploying

```sh
python3 deploy/deploy.py --list
python3 deploy/deploy.py --component <name> [--component <name> ...]
python3 deploy/deploy.py --all
```

`bin/lakectl deploy` is the same thing. Components are idempotent; deploying one twice changes
nothing. A component deploys the functions it owns from the working tree as it is, so deploy from
a tree that passes `bin/lakectl verify`.

Which component owns what is in `docs/architecture.md`. A change under `common/`, `taxonomy/` or
`policy/` is part of every function's package: deploy each component whose function should see it.

`query_api` redeploys the `prod` stage every time, so a route change is live as soon as the
component has run.

To look at a function's output:

```sh
aws logs tail /aws/lambda/al-collector --since 10m
```
