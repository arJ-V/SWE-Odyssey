# What a teammate would tell you first

- What a tenant owns is the list of kinds in the resource manifest, in provisioning order; a kind
  may use what the kinds above it recorded. A new kind needs a handler module with `ensure`,
  `status` and a working `remove`, a state in every state machine that covers the manifest (in
  manifest order for provisioning, reverse order for offboarding), or the gate fails. The queues and
  the secret need the key, so the key has to come before them.
- `ensure` returns the entry that is recorded under `resources.<kind>`; handlers take what they
  need from the record. `ensure` runs again on retries and on backfill, so it has to find what
  exists (recorded id, then name) before creating.
- SQS: creating a queue that exists with a different attribute (such as `KmsMasterKeyId`) is an
  error, and deleting it would lose its messages and start the 60-second name cooldown. Change an
  existing queue with `set_queue_attributes`. A secret's key is changed with `update_secret`.
- Tenant role policies are rendered from the template in `iam/templates/` with variables taken from
  the tenant's record, and tested by cases in `iam/tests/` (`tfctl policy-test`, also run by the
  gate). A case names its resource by kind and by owner (`self` or `other`). The worker evaluates
  the tenant's policy itself before each call it makes for the tenant: if it starts checking a new
  call, every tenant's role policy has to allow it first.
- KMS: a key cannot be deleted immediately. `schedule_key_deletion` takes a waiting period of 7 to 30
  days; the alias is a separate resource and stays until it is deleted.
- The workstation identity cannot write the registry. Changes to existing tenants are made by
  invoking the provisioner function (the way the state machines do), and one-off changes to live
  tenants are also run on deploy as a migration module, so a fresh deploy converges.
- All three functions package the shared `tenancy/` and `iam/` directories; deploy `worker`,
  `provisioning` and `control_api` after changing them.
