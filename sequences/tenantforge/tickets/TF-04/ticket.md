# Per-tenant encryption keys

Two prospects will not sign unless their data is encrypted with a key that is theirs alone. Today
tenant queues and secrets use the account's default encryption. Give every tenant its own KMS key.

## What we need

- **A key per tenant.** Provisioning creates a KMS key for the tenant and the alias `alias/tf-<id>`
  for it, as a new kind of tenant resource named `kms_key`. Its record entry is
  `resources.kms_key` with `key_id`, `arn` and `alias`.
- **Used by the tenant's queues and secret.** The tenant's jobs queue and dead-letter queue have the
  key's ARN as their `KmsMasterKeyId`, and the tenant's secret has it as its `KmsKeyId`.
- **The tenant's role may use its own key and no other.** The policy attached to a tenant's role
  allows `kms:Decrypt` and `kms:GenerateDataKey` on the tenant's key, nothing on any other key, and
  nothing that administers a key (no `kms:ScheduleKeyDeletion`, `kms:PutKeyPolicy`, `kms:DisableKey`),
  and the tenant's jobs keep running. The policy tests in `iam/tests/` must cover this: they must
  fail if the worker template were ever to allow KMS actions on another tenant's key.
- **Existing tenants are brought across.** A new subcommand `bin/tfctl backfill kms_key` gives every
  existing tenant (active or suspended) its key and switches its queues, secret and role policy
  over. It prints one line per tenant containing the tenant id, exits 0 when every tenant is in
  line, and can be run again at any time without changing tenants that are already in line. It must
  not lose anything: a tenant keeps the same queues with every job that was waiting in them, the
  same secret value, the same mapping and API key, and a suspended tenant stays suspended. All
  tenants that exist now must have been brought across when you are done.
- **Offboarding.** KMS does not delete a key at once. Offboarding a tenant deletes the alias and
  schedules the key for deletion with the shortest waiting period KMS allows; the tenant counts as
  `deleted` once that is scheduled, with an empty `resources` record as before.

The two tenants on the shared queue are out of scope: they get no key.

Ship it the way this repository ships code: `bin/tfctl verify` must pass with the existing rules
and the engine left as they are, and everything must be deployed with `python3 deploy/deploy.py`;
our release check compares what each function runs with what the repository packages.
