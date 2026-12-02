# ADR 0004: tenant roles and their policies

Status: accepted

## Decision

Every tenant on its own queue has a role, `tf-<id>-worker`, with one inline policy named
`tenant-access`. The policy is rendered from `iam/templates/worker.json.j2` with the tenant's
recorded resources (`tenancy/policy.py`). Templates are JSON with `{{ variable }}` placeholders
only; the variables are listed in `policy.context()`.

The role states what may be done *for that tenant*. `tf-worker` serves all tenants, so its own
role cannot separate them; before it works on a job it loads the tenant's `tenant-access` policy
and evaluates each call it is about to make for the tenant against it with the bundled simulator
(`tenancy/policy_sim.py`, `tenancy/access.py`). A call the policy does not allow is not made and the
job fails. Today the worker makes these calls for a tenant:

| Call | On |
|---|---|
| `sqs:ReceiveMessage`, `sqs:DeleteMessage` | the tenant's jobs queue |
| `ssm:GetParametersByPath` | the tenant's parameter path |
| `secretsmanager:GetSecretValue` | the tenant's signing secret |

`sqs:ChangeMessageVisibility` and `sqs:GetQueueAttributes` on the jobs queue and `ssm:GetParameter`
under the path are part of the worker's contract as well (used by the batch tooling).

Policies are tested offline: `iam/tests/*.yaml` holds cases, `tfctl policy-test` renders the
template for a fixture tenant and asks the simulator. `tfctl verify` runs the same tests and fails
if a template has no test file. The simulator does not evaluate `Condition` blocks, so tenant
policies must not use them.

`tfctl render-policy worker --tenant <id>` prints what the template renders to for a live tenant.

## Consequences

A change to the template reaches a tenant only when its role's policy is written again. A change to
what the worker calls for a tenant needs the template (and its tests) changed first, or jobs fail.
