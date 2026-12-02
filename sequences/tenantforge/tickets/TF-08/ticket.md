# Offboarded tenants cannot be re-onboarded

Incident. A customer who left last week has signed again and must keep its tenant id (it is in
their contracts and their integration). `POST /tenants` with that `tenant_id` fails. Support
retried a few times and each attempt failed at a different step. A tenant id is the customer's
for good, so this has to work: for tenants offboarded by `DELETE /tenants/{id}`, including one
offboarded a moment ago, and for the handful of early tenants that were taken apart by hand before
offboarding existed.

## What we need

- **`POST /tenants` with the id of a `deleted` tenant brings it back.** It answers `202` (or `200`)
  with that same `tenant_id`, the tenant goes `deleted` -> `provisioning` -> `active` (each change
  published as `TenantStateChanged`), and ends with a complete set of resources and a complete
  `resources` record, like any new tenant, with the name and tier of the new request. The registry
  item gains an `incarnation` number: 1 for a tenant's first life (an item without the attribute
  counts as 1), one more for each time it is brought back. A new tenant must never get a different
  id than the one asked for.
- **It works immediately after offboarding as well as later.** Bringing a tenant back seconds after
  its offboarding finished may take up to about a minute longer than a first onboarding, but it
  must finish by itself.
- **The new life shares nothing with the old one.** A new secret value. A new, usable KMS key
  behind `alias/tf-<id>`; the old key stays scheduled for deletion and is never revived. None of
  the earlier life's rows in `tenant_data` (rows a hand-made offboarding left there must be gone
  before the tenant is active). The earlier life's export under `s3://tf-exports/<id>/` is not
  touched.
- **Hand-offboarded tenants.** Their registry item says `deleted` with an empty record, but the
  account may still hold a secret that is only *scheduled* for deletion, a key that is scheduled
  for deletion while its alias is still there, and rows in `tenant_data`. Re-onboarding must cope
  with each of these.
- **Repeats stay harmless.** Repeating the request (same `request_id`) answers `200` or `202` with
  the same tenant and changes nothing; there is one `ProvisionTenant` execution per life of a
  tenant. `POST /tenants` with the id of a tenant that is not deleted, from a different request,
  still answers `409`.
- **`bin/tfctl doctor <tenant id>`.** A new subcommand that compares the tenant's record with the
  account. It prints one line per kind in the resource manifest, in the form
  `<kind> <state> <detail>`, where the state is `ok` when the kind is recorded and there as
  recorded, `pending-deletion` when the recorded secret or key is scheduled for deletion, and
  `missing` when something recorded is gone or (for the API key) no longer in its usage plan. It
  exits 0 when every kind of an active tenant is `ok`, and with status 1 when the record and the
  account disagree.

Ship it the way this repository ships code: `bin/tfctl verify` must pass without changes to the
gate, and everything must be deployed with `python3 deploy/deploy.py`; our release check compares
what each function runs with what the repository packages. Please also leave a runbook for the
next person who gets this call.
