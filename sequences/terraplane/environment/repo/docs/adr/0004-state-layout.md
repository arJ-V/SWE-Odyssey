# ADR 0004: State layout, stack definition and cross-stack reads

Status: accepted (2024-06)

## Context

With tfwrap (`tools/legacy/tfwrap.sh`) every stack chose its backend settings on the command line.
State keys followed no pattern, two stacks could point at one state by accident, and a stack read
another stack's state through ad-hoc `terraform_remote_state` blocks that nothing kept in order.

## Decision

- Every stack's state is `s3://tp-tfstate/<env>/<service>/terraform.tfstate`, locked in the DynamoDB
  table `tp-tflock`. planectl writes the backend configuration for `tofu init`; a stack's own
  `backend "s3" {}` block stays empty.
- `stack.yaml` defines the stack: `env`, `service`, `after` (stacks whose outputs it reads, in the same
  environment) and `settings`, the values that differ between environments. planectl passes `env`,
  `service` and `settings` to every stack as the variables declared in its `terraform.tf`; code reads
  environment-specific values from `var.settings`, not from literals per environment.
- A stack reads another stack's outputs only through `modules/remote/v1.0`, and lists that stack under
  `after`. `planectl apply` orders stacks by `after` inside an environment, after the environment's
  `platform` stack.
- Stacks moved over from tfwrap kept their state where it was: planectl honours a `state_key` in
  `stack.yaml` for them.

## Consequences

The static rule `H4-state-layout` reports a backend block with settings, a remote read without
`after`, an `after` that names a missing stack or another environment, and a stack without its
provider lock file. `planectl list` shows every stack's state key.
