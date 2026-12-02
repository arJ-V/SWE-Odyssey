# tenantforge

The control plane of a multi-tenant job-processing product. A customer is a *tenant*. Creating a
tenant provisions a set of resources that belong to that tenant alone (a jobs queue with its
dead-letter queue, the mapping that feeds the queue to the worker, settings, a signing secret, a
role, an API key); the tenant then submits jobs through the API and the worker runs them.

## Layout

```
bin/tfctl                 the command-line tool: deploy, verify, policy-test, render-policy, show-tenant
deploy/                   deploy.py, support.py, components/ (one module per component), migrations/
services/control/         Lambda tf-control: the routes of ControlAPI
services/provisioner/     Lambda tf-provisioner: one lifecycle step per invocation
services/worker/          Lambda tf-worker: runs jobs
tenancy/                  the resource manifest, its handlers, names, registry, states, policies
machines/                 state machine definitions (Amazon States Language)
contracts/                event, API and data contracts
iam/                      platform role policies, tenant policy templates and their tests
gate/                     the rules behind `tfctl verify`
tools/                    operator scripts (submit_job.py, seed.py, fault_drill.py, ...)
docs/                     architecture.md, emulator-differences.md, adr/, runbooks/
```

## Deploying

```
python3 deploy/deploy.py --list
python3 deploy/deploy.py --all
python3 deploy/deploy.py --component control_api --component worker
bin/tfctl deploy --component provisioning
```

Components are idempotent and deploy in `ORDER`. `control_api` publishes a new deployment of
stage `prod` every time it runs, so a route change is live once the component has been deployed.
`seed` creates the seed tenants through the API if they are missing; `migrations` runs the
modules in `deploy/migrations/`.

**Packaging.** A function's zip is its `services/<name>/` directory at the top level (handler
`handler.lambda_handler`) plus the shared directories `common/`, `tenancy/`, `contracts/` and
`iam/` under their own names. All three functions therefore carry the tenancy code: a change
under a shared directory is live in a function only after that function's component has been
deployed (`worker`, `provisioning`, `control_api`).

## Before you push

```
bin/tfctl verify
```

runs the house rules in `gate/rules/` over the repository (it makes no AWS calls). The rules
exist because of the decisions recorded in `docs/adr/`. A change that does not pass is not
merged.

## Looking at a tenant

```
bin/tfctl show-tenant h3k7m2qp5xwa
tools/submit_job.py h3k7m2qp5xwa --value "hello" --wait
tools/audit_tail.py
```

The workstation's AWS identity can read everything. It cannot write the registry, tenant data or
a tenant's queue directly: those change only through the API and the functions behind it.
