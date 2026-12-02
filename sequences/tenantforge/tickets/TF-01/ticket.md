# Retried provisioning leaves broken tenants

Support keeps finding tenants that never leave `provisioning`. It happens when a provisioning step
hits a transient error and the machine tries again, and when a client repeats `POST /tenants`
because its first call timed out. The provisioner's log then shows errors about things that already
exist, and for some tenants there are two `ProvisionTenant` executions. `tfctl show-tenant` shows
such tenants half built and half recorded.

Provisioning has to be safe to run any number of times for the same tenant.

## What we need

- **A retried provisioning finishes.** If a step fails once (including in the worst place: after the
  step created its resource, before that was recorded) and the machine tries again, the tenant
  becomes `active`. We will test this with a fault drill (`docs/runbooks/fault-drills.md`) on an
  `ensure` step of a new tenant.
- **Exactly one of each resource.** However many times provisioning ran for a tenant, the account
  holds one jobs queue and one dead-letter queue, one mapping from the jobs queue to the worker,
  its 14 settings, one signing secret, one role and one API key in one usage plan, and the
  tenant's jobs run.
- **The record names everything that exists.** The tenant's `resources` record has an entry for
  every kind, with the fields the record has today (`queue`: `url`, `arn`, `dlq_url`, `dlq_arn`;
  `mapping`: `uuid`; `parameters`: `path`; `secret`: `name`, `arn`; `role`: `name`, `arn`;
  `api_key`: `id`, `usage_plan_id`), and each names the resource that is really there.
- **Running it again changes nothing.** Starting `ProvisionTenant` again for a tenant that is
  already `active` (input `{"tenant_id": "<id>", "attempt": 0}`, as today) succeeds, and afterwards
  the tenant is exactly as before: same record, same `version`, same secret value, same API key, no
  `TenantStateChanged` event.
- **A repeated request is the same request.** `POST /tenants` with a `request_id` that was used
  before answers `200` or `202` with the `tenant_id` of the tenant that request created, whether
  the repeat arrives while the tenant is still provisioning, at the same moment as the original, or
  after the tenant is active. There is one tenant for a `request_id`, and one `ProvisionTenant`
  execution for a tenant created this way. The registry item keeps the `request_id`.

Creating a tenant without a `request_id` keeps working as it does now.

Ship it the way this repository ships code: `bin/tfctl verify` must pass, and the change must be
deployed with `python3 deploy/deploy.py` (all three functions carry the tenancy code; our release
check compares what each function runs with what the repository packages). Do not change the
verify gate itself.
