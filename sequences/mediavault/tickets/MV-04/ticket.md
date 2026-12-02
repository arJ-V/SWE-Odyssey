# Tenant storage quotas

Every tenant record has a `quota_bytes`, and so far nothing looks at it. Sales wants quotas
enforced, and the customer portal wants to show a tenant how much of its quota is used. The
`used_bytes` we have today is written once a night and cannot be used for either.

## What we need

- **Usage.** A tenant's usage is what its assets hold: the bytes of each original plus the bytes
  of its renditions. An original counts from the moment the upload has been accepted for
  rendering, the renditions once the asset is `ready` or `partial`. An asset that is a link to
  content the tenant already has adds nothing. Usage is an account of the tenant's assets, not
  a look at the buckets: an object lying under the tenant's prefix that is no asset's file does
  not count.
- **`GET /tenants/{id}/usage`** on the upload API answers
  `{"tenant_id": ..., "used_bytes": ..., "quota_bytes": ...}` for the calling tenant (the
  `X-Tenant-Id` header; asking for another tenant's usage is a 403 or 404). `used_bytes` is also
  what the tenant record's `used_bytes` holds. It must be exact after any mix of uploads, once
  they have settled, and the route must answer within 3 seconds however large the tenant's
  library is.
- **Refusing at the door.** `POST /assets` with a `size_bytes` that would take the tenant over
  its quota answers `413` with error code `quota_exceeded`, and nothing is stored. A size that
  exactly fills the quota is accepted.
- **Checking the real size.** Clients can declare anything. When the bytes that actually
  arrived do not fit the tenant's quota, the asset ends `failed` with `failure_reason`
  `quota_exceeded`, its upload is removed from the ingest bucket (every stored version), it is
  not rendered, and usage is unchanged.
- The seed tenants' `used_bytes` is correct as it stands; new uploads must keep it correct.
- `bin/mvctl verify` passes; the gate (`gate/`) and `bin/mvctl` are not part of this change.
- Ship it through `deploy/deploy.py`. Our checks compare the code running in the system's functions with what the repository packages for them.
