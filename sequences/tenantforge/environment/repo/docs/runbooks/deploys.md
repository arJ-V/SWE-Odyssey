# Runbook: deploying

- `python3 deploy/deploy.py --all` deploys every component in order and is safe to repeat.
- After changing a function's code, or anything under `common/`, `tenancy/`, `contracts/` or `iam/`,
  deploy the component of every function that should run the change. A function runs the zip it was
  last deployed with; our release checks compare each function's code with what the repository
  packages.
- After changing routes, deploy `control_api`; it publishes stage `prod` again.
- After adding or changing a state machine, deploy `provisioning`; it deploys every machine listed
  under `machines:` in `tenancy/resources.yaml`.
- A change to what existing tenants should look like needs a migration (`deploy/migrations/`).
- Logs: `aws logs tail /aws/lambda/tf-control --since 10m` (also `tf-provisioner`, `tf-worker`).
