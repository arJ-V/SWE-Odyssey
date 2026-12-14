# Tenant storage quotas

Every tenant has a `quota_bytes` and nothing enforces it. Sales wants quotas enforced and the portal
wants to show each tenant its usage. The nightly `used_bytes` is neither current nor right.

## What we need

- A tenant's usage is what its assets hold: each original from the moment its upload is accepted
  for rendering, its renditions once the asset is `ready` or `partial`. An asset that links to
  content the tenant already holds adds nothing. Objects that are no asset's file do not count, and
  neither does a poster frame the client chose (`poster`): it is the client's, not storage we count.
  Where a tenant's contract says some of its storage does not count, it does not.
- `GET /tenants/{id}/usage` on the upload API answers `{"tenant_id", "used_bytes", "quota_bytes"}`
  for the calling tenant (`X-Tenant-Id`; another tenant's is 403 or 404), within 3 seconds however
  large the library. `used_bytes` is also on the tenant record. It is exact, for every tenant and
  everything it stored before, from the moment this release is deployed, and stays exact after
  any mix of uploads once they settle.
- `POST /assets` with a `size_bytes` that would take the tenant over its quota answers `413`
  `quota_exceeded` and stores nothing; one that exactly fills it is accepted.
- When the bytes that arrive do not fit, the asset ends `failed` with `failure_reason`
  `quota_exceeded`, its upload is removed (every version), it is not rendered, and usage does not
  change.
- The gate (`gate/`) and `bin/mvctl` are not part of this change.
- Our documented rules still hold. `bin/mvctl verify` must pass, and the change ships with
  `python3 deploy/deploy.py`; our checks compare the code running in the functions with what the
  repository packages.
