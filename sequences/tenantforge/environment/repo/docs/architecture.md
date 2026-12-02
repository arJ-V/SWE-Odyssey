# Architecture

## Components

| Component (deploy) | Resources | What it does |
|---|---|---|
| `registry` | DynamoDB `tenants`, `tenant_data` | The tenant registry and the tenants' job results |
| `audit` | EventBridge bus `tf-bus`, rule `tf-audit-all`, SQS `tf-audit` | Lifecycle events and their archive queue |
| `cells` | SSM `/tf/cells/<cell>/*`, `/tf/placement/default-cell` | Cell settings and placement |
| `worker` | Lambda `tf-worker` | Runs jobs from every queue mapped to it |
| `legacy_shared` | SQS `tf-shared-jobs` and its mapping to `tf-worker` | The shared jobs queue of the two earliest tenants |
| `provisioning` | Lambda `tf-provisioner`, state machine `ProvisionTenant` | Creates a tenant's resources |
| `control_api` | REST API `ControlAPI` (stage `prod`), Lambda `tf-control`, usage plans `tf-basic`, `tf-pro` | The public API |
| `seed` | (none of its own) | Seed tenants and jobs, created through the API |
| `migrations` | (none of its own) | One-off changes to existing tenants |

## A tenant's life

```
POST /tenants ──> tf-control ──> registry item (state provisioning)
                       └──────> ProvisionTenant ──> tf-provisioner, once per manifest kind ──> state active

POST /tenants/{id}/jobs (x-api-key) ──> tf-control ──> the tenant's jobs queue ──> tf-worker ──> tenant_data
```

`tenancy/resources.yaml` is the list of what a tenant owns. For each kind there is a handler in
`tenancy/handlers/`; `tf-provisioner` runs one handler operation per invocation
(`tenancy/dispatch.py`), and the state machine decides which and in what order. What a handler
made is recorded on the tenant's registry item under `resources.<kind>`, and everything that
later needs the resource reads it from there (ADR 0005).

The API key is checked twice: API Gateway accepts it only if it is a live key in a usage plan of
the stage, and `tf-control` then checks that it is the key recorded for the tenant in the path.

## The worker and tenant roles

`tf-worker` serves every tenant. For each job it loads the tenant's registry item, checks that
the message arrived on the tenant's own queue, and then checks every call it is about to make for
the tenant against the policy attached to the tenant's role (ADR 0004). It reads the tenant's
settings, signs the output with the tenant's secret and stores the result in `tenant_data` under
`TENANT#<id>` / `JOB#<job id>`, with the tenant's running sequence number (`run_seq`) and a count
of how often the result was written (`runs`).

## Events

Every change of a tenant's state is published as `TenantStateChanged` on `tf-bus`
(`contracts/events/TenantStateChanged.json`). The rule `tf-audit-all` copies everything on the bus
to the queue `tf-audit`, which nothing consumes: it is the audit trail. Read it without deleting
(`tools/audit_tail.py`).

## Cells

A cell is a placement unit with its own settings (worker function, queue timings). There are two,
`a` and `b`; new tenants are placed in the cell named by `/tf/placement/default-cell`. See ADR 0007.

## What is not here yet

Suspending a tenant, offboarding and moving a tenant between cells are not built. The handlers'
`remove` functions are placeholders.
