# What a teammate would tell you first

- A tenant is the kinds in the resource manifest; each kind's handler `ensure` creates what is
  missing and returns the record entry. `bin/tfctl backfill <kind>` already runs `ensure` for every
  kind from the first one whose status is not `ok`, through the provisioner: it is the way to give
  an existing tenant what it lacks. The two shared tenants have placeholder entries
  (`{"mode": "shared"}`, for the queue with the shared queue's URL) that must be dropped first, or
  the queue handler will find "its" queue by recorded URL and adopt the shared queue.
- Records are keyed by cell (`resources.<cell>.<kind>`), names come only from the naming module, and
  later operations use the record. The worker evaluates the tenant's role policy before each call
  it makes for a tenant, so a tenant without a role and key cannot run jobs once the shared
  exception is gone.
- The workstation identity cannot write the registry or send to tenant queues; the provisioner
  function can. Removing live resources that the repository no longer describes is done by a
  migration module, which runs on every deploy and must do nothing when there is nothing left to do
  (a fresh account has no shared queue).
- Queues are deleted through the cooldown module (the gate fails direct deletes). A mapping has to
  be enabled when it is deleted, or it stays listed as `Deleting` for ever.
- Policy tests live in `iam/tests/`; `platform.yaml` has a case that expects the worker role to be
  allowed on the shared queue.
- Platform role policies are the JSON files in `iam/`, applied by each role's deploy component; all
  three functions package `tenancy/`, `common/` and `iam/`, so deploy `worker`, `provisioning` and
  `control_api`.
