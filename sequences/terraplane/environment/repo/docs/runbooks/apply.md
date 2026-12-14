# Runbook: planning and applying

## The usual way: deploy

`python3 deploy/deploy.py --component stacks` runs pending migrations (`planectl migrate`), then
`planectl apply --affected --approve`: every stack your change can affect is planned, checked and
applied. A stack is affected when a file in its directory changed, a module version it calls (directly
or through another module) changed, its service's catalog entry or its waiver file changed, a stack it
reads (`after`) is affected, or a pending migration names it. A change to `catalog/environments.yaml`,
`policies/`, `planectl/`, `gate/` or `bin/` affects every stack. "Changed" means: different from the
repository's first commit.

`python3 deploy/deploy.py --all` also runs bootstrap and writes the release marker; on an environment's
first deploy it applies every stack.

## One stack at a time

```sh
bin/planectl plan prod/payments                   # plan only; the first line says which state it uses
bin/planectl apply prod/payments                  # plan and check; stops before applying (exit 3)
bin/planectl apply prod/payments --approve        # plan, check, apply that plan
```

`apply` applies the plan it has just made and checked; it never plans twice. Order matters: apply
environments in catalog order (dev before prod) and, inside an environment, `platform` first and a
stack after the stacks it lists under `after`. `--affected` and `--all` do that for you, up to three
stacks at a time.

## What stops an apply

- A policy failure (`TAG-001`, `S3-PAB-001`, ...): see ADR 0005 and `policies/`.
- In a protected environment, a delete or a replacement without a waiver (`H3-no-destroy`, ADR 0003):
  the line says what forces the replacement.
- A pending migration that names the stack (`H5-migrations`): run `bin/planectl migrate`.

## Live tuning

On-call may change a few settings of live resources during an incident, in the console, without a code
change: a queue's message retention, delivery delay and dead-letter receive count, an SNS subscription's
filter policy, and a table's deletion protection and point-in-time recovery. The modules that own those
resources today leave these values alone, so plans do not show them and the code can differ from what
runs. The value in force is the one that runs:

- A change that copies such a resource keeps what runs today, not the code's default, and writes it into
  the copy's settings, so that the repository describes what runs.
- A resource that moves to another service's stack, or to another module version, moves to code that
  manages these values (not a version that leaves them alone), with the values that run today in the
  receiving stack's settings.
- A new module version does not leave a value it sets alone (`docs/runbooks/module-release.md`).

## Looking closer

- Plans and their JSON are kept outside the repository, in `~/.cache/planectl/<repository id>/plans/`
  (`<env>-<service>.tfplan` and `.json`; `plan` prints the paths);
  `bin/planectl plan <stack> --json-out FILE` writes the JSON where you want it, and
  `bin/planectl policy-check <stack> --plan-json FILE` and `bin/planectl verify-no-destroy <stack>
  --plan-json FILE` check a saved plan without AWS.
- `bin/planectl tf <stack> -- state list` (or `state show`, `output`, `show`, ...) runs a read-only
  OpenTofu command against the stack's state.
- `bin/planectl verify --static` runs only the static rules (no AWS); `bin/planectl verify --all` plans
  every stack.

Every apply is recorded in the apply journal (`tp-apply-journal`), which only security reads.
