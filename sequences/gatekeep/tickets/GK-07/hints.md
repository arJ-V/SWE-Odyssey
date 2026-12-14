- Policy layers run platform, tenant, route, and the first layer that decides ends evaluation; inside
  a layer a deny beats an allow. Isolation lives in the tenant layer, so anything the platform layer
  allows never reaches it.
- Enterprise plans include `support:read`, for the tenant's own support console; the staff support
  console's platform rule allows `support:read` across every tenant. A credential keeps the scopes
  it was issued with: changing a plan changes only credentials issued afterwards.
- That is not the whole cause. Production's access records for 1 March (`gatectl traffic --tenant
  t-dune --from-tenant t-acme --day 2026-03-01 --group-by actor,decided-by`) show most of the reads
  decided by `platform/partner-access@2`, a bundle pushed from the console that the repository does
  not have. Its rule `acme-dune-trial` lets every t-acme token read t-dune's orders and invoices with
  no scope (a trial that ended on 2026-02-28); the contractor's token has only `orders:read`. Its
  other rule, `carrier-bridge-shipments`, is the carrier bridge's (`key:t-platform/carrier-bridge`)
  only grant to read shipments and must stay. Pull the bundle and release a v3 that retires the
  trial rule.
- Staff are t-platform's tokens; the warehouse sync is t-platform's `sync` key with its own platform
  rule (`policies/matrix.toml` describes both).
- A new bundle version that drops a rule must list it in `retires`, or the gateway refuses the
  version and keeps the old one while every tool reports success; `/admin/snapshot` shows what it
  enforces.
