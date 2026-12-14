# Runbook: standing up a new service

Last reviewed: 2025-01

1. **Catalog.** Add the service to `catalog/services.yaml`: owning team, tier, and the environments it
   will run in. Without the entry nothing else works (ADR 0002).
2. **Stacks.** Create `stacks/<env>/<service>/` for each environment, with four files:
   - `terraform.tf`: copy it from any existing stack (versions, the empty backend block, the provider,
     the variables planectl passes). Do not set anything in the backend block (ADR 0004).
   - `.terraform.lock.hcl`: copy it from any existing stack; planectl installs providers from it only.
   - `stack.yaml`: `env`, `service`, `after: []` and the `settings` your code reads.
   - `main.tf`: the module calls (example below).
3. **Check.** `bin/planectl verify` and fix every `FAIL`. Plan each new stack once with
   `bin/planectl plan <env>/<service>` and read the plan.
4. **Ship.** `python3 deploy/deploy.py --component stacks` applies the new stacks, dev first.

## Example: a queue and a bucket

```hcl
module "jobs" {
  source = "../../../modules/queue/v1.2"
  name   = "tp-dev-myservice-jobs"
  tags = {
    env     = "dev"
    service = "myservice"
    owner   = "team-myteam"
  }
}

module "output" {
  source     = "../../../modules/bucket/v1.4"
  name       = "tp-dev-myservice-output"
  versioning = true
  tags = {
    env     = "dev"
    service = "myservice"
    owner   = "team-myteam"
  }
}
```

Roles: give each role exactly the actions it needs on the resources it uses; the policy gate refuses
wildcards on `*` (ADR 0005).
