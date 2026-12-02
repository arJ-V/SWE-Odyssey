# Usage report

`used_bytes` on a tenant is written by the nightly usage report, a batch job outside this
repository. It adds up, per tenant, the size of every original and rendition the tenant's
assets hold, and writes the total to the tenant record. Between runs the number is stale:
uploads of the current day are not in it.

`python3 tools/tenants.py` prints each tenant's quota, recorded usage and asset counts.
`quota_bytes` is informational today; nothing refuses an upload because of it.
