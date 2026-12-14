# terraplane infrastructure

The platform team's infrastructure repository: every AWS resource our services own, as OpenTofu,
one stack per service and environment, built from shared house modules and applied with
`bin/planectl`.

| Path | What |
|---|---|
| `stacks/<env>/<service>/` | One stack: `main.tf`, `terraform.tf`, `stack.yaml`, `.terraform.lock.hcl` |
| `modules/<name>/<version>/` | House modules; `modules/registry.lock` lists the published versions |
| `catalog/` | Services (owner, tier, environments) and environments (order, protection) |
| `policies/` | The policy gate (OPA/Rego, run by conftest on every plan) and its tests |
| `waivers/` | Written exceptions to the no-destroy rule of protected environments |
| `migrations/` | State changes as code |
| `bin/planectl`, `planectl/`, `gate/` | The tool and its rules |
| `deploy/` | The deploy entry point (bootstrap, stacks, the release marker) |
| `docs/` | Architecture, decisions (`docs/adr/`), runbooks, conventions |

## Working on a stack

```sh
bin/planectl list                          # stacks, in apply order
bin/planectl plan dev/payments             # plan one stack (nothing is applied)
bin/planectl verify                        # the house rules, on what you changed
bin/planectl apply dev/payments --approve  # plan, check and apply one stack
```

`bin/planectl --help` lists every command. Read `docs/runbooks/apply.md` before your first apply.

## Deploying

```sh
python3 deploy/deploy.py --all                 # bootstrap, migrations and stacks, the release marker
python3 deploy/deploy.py --component stacks    # migrations, then every stack your change affects
python3 deploy/deploy.py --list
```

The tools find the AWS endpoint and credentials in the environment (`AWS_ENDPOINT_URL`,
`AWS_SHARED_CREDENTIALS_FILE`, `AWS_DEFAULT_REGION`). OpenTofu and its provider are installed on the
workstation image and never downloaded.

## Docs

- `docs/architecture.md`: how the pieces fit together
- `docs/adr/`: the house rules and why we have them
- `docs/runbooks/`: new services, applies, waivers, module releases, state operations
- `docs/conventions/naming.md`: resource names
