Since last night's policy deploy, tenants can read each other's data: t-birch's support desk opened
an order that belongs to t-acme.

Get isolation back, and make sure a policy bundle the gateway cannot compile can never loosen
anything again: from then on the gateway keeps enforcing the last version of that bundle it did
compile, and the rest of the deploy still takes effect. Operators need to see it happen: every deploy or
reload at which a bundle fails to compile adds one to a counter `gk_policy_reload_failures_total`
with labels `layer` and `bundle` (the bundle's name, as in `tenant-isolation`) on the admin metrics
endpoint, and have `GET /admin/snapshot` report each bundle's `enforced` version
beside its active `version` (`null` when it enforces none). A gateway that starts while a bundle's
active version cannot be compiled has no version to fall back on: it answers every request that
bundle governs with 503 and our error code `policy_unavailable` until a version it can compile is
deployed.
