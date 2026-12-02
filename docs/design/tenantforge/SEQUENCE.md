# tenantforge

<!-- sequence: tenantforge | ticket prefix: TF | tool: tfctl -->

| | |
|---|---|
| Sequence id | `tenantforge` |
| Ticket prefix | `TF` |
| Tool | `tfctl` |
| LocalStack services | `apigateway,dynamodb,events,iam,kms,lambda,logs,s3,secretsmanager,sqs,ssm,stepfunctions,sts` |
| Time budget | 1800 s per ticket |

The control plane of a multi-tenant job-processing product. Creating a tenant provisions a set
of per-tenant resources; everything later in a tenant's life has to account for every one of
them. The sequence makes provisioning safe to retry, adds suspension, offboarding, per-tenant
keys and moves between cells, removes a shared legacy queue, and ends with tenants that cannot
be brought back.

## Components at the base

| Component | Resources | Role |
|---|---|---|
| `control_api` | REST API `ControlAPI` (stage `prod`, API keys, one usage plan per tier), Lambda `tf-control` | `POST /tenants`, `GET /tenants/{id}`, `POST /tenants/{id}/jobs` |
| `registry` | DynamoDB `tenants` (PK `tenant_id`; `state`, `cell`, `version`, `resources` map) | Source of truth |
| `provisioning` | State machine `ProvisionTenant`, Lambda `tf-provisioner` | Creates per-tenant resources |
| `worker` | Lambda `tf-worker`, one SQS mapping per tenant queue, DynamoDB `tenant_data` (PK `TENANT#<id>`) | Runs jobs |
| `legacy_shared` | SQS `tf-shared-jobs`, mapping to `tf-worker` | Old shared queue for two early tenants |
| `audit` | EventBridge bus `tf-bus`, SQS `tf-audit` | Lifecycle events |
| `cells` | SSM parameters under `/tf/cells/<cell>/` | Two cells, `a` and `b` |

Per-tenant resources at the base: SQS queue `t-<id>-jobs`, DLQ `t-<id>-jobs-dlq`, worker mapping,
SSM parameters under `/tf/tenants/<id>/` (14 of them), secret `tf/<id>/webhook-signing`, IAM
role `tf-<id>-worker`, API key in the tier's usage plan.

Operator scripts in `tools/`: `submit_job.py`, `seed.py`. Seed: 8 active tenants, two of them
on the shared queue.

## House mechanisms (build into the base)

- **H1 Resource manifest.** `tenancy/resources.yaml` lists every per-tenant resource kind with
  three handlers in `tenancy/handlers/<kind>.py`: `ensure`, `status`, `remove`. Provisioning
  walks the manifest in order. `tfctl verify` fails if a kind lacks a handler, if code creates a
  per-tenant resource outside a handler, or if a state machine that claims to cover the manifest
  skips a kind. At the base only `ensure` and `status` are required; `remove` stubs raise.
- **H2 Naming.** Tenant ids are 12 lowercase base32 characters. Every per-tenant name is
  `t-<id>-<purpose>` or a path containing `<id>`, built by `tenancy/names.py`. `verify` fails on
  names built elsewhere.
- **H3 Tenant states.** `provisioning`, `active`, `suspended`, `offboarding`, `deleted`. Moves go
  through `tenancy/state.py:transition()`, conditional on `version`, and every move publishes
  `TenantStateChanged` on `tf-bus` with a schema in `contracts/events/`.
- **H4 Policy templates.** Tenant roles are rendered from `iam/templates/*.json.j2`.
  `tfctl policy-test` evaluates rendered policies with the bundled simulator against
  `iam/tests/*.yaml` cases; `verify` runs it. A tenant's role must be denied on any other
  tenant's resources.
- **H5 Recorded resources.** A handler's `ensure` records what it created in the tenant's
  `resources` map (ARNs, mapping UUIDs). Later operations use the record, never a lookup by
  guessed name.

`tfctl` subcommands at the base: `deploy`, `verify`, `policy-test`, `show-tenant`.

## Platform facts

| ID | Fact | Fallback if the emulator does not show it |
|---|---|---|
| P1 | Creating an SQS queue whose name exists with different attributes is an error; with identical attributes it returns the existing queue | None |
| P2 | A deleted queue's name cannot be reused for 60 seconds | Enforce in the queue handler with a tombstone parameter |
| P3 | Deleting a secret schedules it; the name stays taken until the window ends unless deletion is forced, and a scheduled secret can be restored | None |
| P4 | A KMS key cannot be deleted at once: deletion is scheduled with a waiting period, and its alias is a separate resource | None |
| P5 | Creating a second event source mapping for the same queue and function fails; a mapping can be disabled without deleting it | None |
| P6 | `GetParametersByPath` returns at most ten parameters per page | None |
| P7 | `StartExecution` with a used name and different input fails; with identical input it returns the existing execution | None |
| P8 | An API key works only while associated with a usage plan that covers the stage | If keys are not enforced, `tf-control` checks the association itself |
| P9 | In policy evaluation an explicit deny wins, and `t-*` in a resource matches every tenant | Simulator-based; no emulator dependence |

## Chain

| ID | Kind | Title | Builds on |
|---|---|---|---|
| TF-01 | debug | Retried provisioning leaves broken tenants | base |
| TF-02 | feature | Suspend and resume | TF-01 |
| TF-03 | feature | Offboarding | TF-01, TF-02 |
| TF-04 | change | Per-tenant encryption keys | TF-01, TF-03 |
| TF-05 | debug | A tenant can reach another tenant's queue | TF-04 |
| TF-06 | feature | Move a tenant between cells | TF-02, TF-03, TF-04 |
| TF-07 | removal | Retire the shared queue | TF-01, TF-05, TF-06 |
| TF-08 | incident | Offboarded tenants cannot be re-onboarded | all |

Ticket specifications are in `tickets/`, one file per ticket.
