# gatekeep architecture

gatekeep is the API gateway in front of the order platform's six internal services. Tenants (the
platform's B2B customers), their integrations and the platform's own staff call it; it
authenticates every request, decides whether it may go through, limits it, and proxies it.

```
client ──► :8080 gatekeep ──► orders-svc  ledger-svc  files-svc  admin-svc  reports-svc  sync-svc
              │    ▲
              │    └─ snapshot (routes, upstreams, tenants, keys, limiters, compiled policy)
              ▼         rebuilt from Postgres on NOTIFY gk_config / POST /admin/reload
           Postgres: schema gk (configuration, credentials), schema audit (the audit trail)
```

## Request path

Every request on the proxy listener passes the slot stack (ADR 0001, `gateway/stack.toml`):

1. **trace**: correlation id (`X-GK-Correlation`), client address; renders every error response
   (ADR 0006); wraps the response body so completion hooks run when it has been sent.
2. **normalize**: the request path every later slot sees, and the route it matches
   (`gateway/routes.toml`, ADR 0004).
3. **auth**: the credential the route accepts becomes a principal (ADR 0002).
4. **tenant**: the credential's tenant and plan (ADR 0002).
5. **limits**: the limiters of the route's tier (ADR 0005).
6. **policy**: the route's write scope, then the policy layers (ADR 0003).
7. **proxy**: the upstream request under the header contract (ADR 0008), or one of the gateway's
   own routes (`GET /healthz`, `POST /v1/tokens/child`, `POST /oauth/token`).

The admin listener (`:9901`, header `X-GK-Admin-Token`) serves `POST /admin/reload`,
`GET /admin/snapshot`, `GET|POST /admin/clock`, `GET /admin/metrics` and `GET /admin/explain`
(`docs/api/admin.md`; the proxy listener's reference is `docs/api/proxy.md`).

## Configuration

Routes, upstreams, limits, headers, metrics, the error taxonomy and policy bundles live in this
repository as TOML. `gatectl deploy` writes them to Postgres and notifies the gateway, which
rebuilds one snapshot from the database and swaps it in (ADR 0001). Nothing is read from the
repository at run time.

## The upstream services

Not in this repository; their teams own them. `crates/gk-devupstream` imitates them for local
work (runbook local-dev.md). What the gateway relies on:

| Service | Address | Contract |
|---|---|---|
| orders-svc | `orders-svc.internal:9001` | Orders, catalog, shipments under `/t/{tenant}/...`. Answers within 2 s or is taken as down |
| ledger-svc | `ledger-svc.internal:9002` | Invoices, ledger, payments; invoice exports |
| files-svc | `files-svc.internal:9003` | Tenant files. Streams bodies (exports run for minutes); the gateway gives it 60 s for the response head |
| admin-svc | `admin-svc.internal:9004` | The tenant console's API. Its **audit view**, `GET /t/{tenant}/admin/audit`, lists the tenant's entries of `audit.events`, newest first, each with `at`, `kind`, `correlation_id` and `detail`; it never shows `internal` (ADR 0005). Tenants read their audit trail there |
| reports-svc | `reports-svc.internal:9005` | Finance reports under `/t/{tenant}/reports`, and the legacy report pulls under `/legacy/reports/<name>` and `/legacy/export/<name>`, which take the tenant from the `tenant` query parameter and answer 400 without it. Report names contain `/` (quarterly reports are `Q3/2026`, sent as `Q3%2F2026`) |
| sync-svc | `sync-svc.internal:9006` | Webhook subscriptions; also runs the nightly warehouse sync, which reads every tenant's orders and invoices through the gateway with the platform's sync key |

Like most application servers, every one of them percent-decodes the path it receives and
resolves `.` and `..` before routing. They trust `X-GK-Tenant` and `X-GK-Principal` (ADR 0008).

## Data

Schema `gk` (owned by the gateway's database role; `db/README.md`): tenants, plans and scopes,
token keys and issued tokens, API keys, children minted by the child endpoint, legacy Basic logins,
tenant settings, routes, upstreams, limit rules, settings, policy bundles, migrations. The
repository owns the configuration (routes, upstreams, limits, the taxonomy, its bundles) and the
scope catalog; the rest is production data, kept through the console (ADR 0011).

Schema `audit` belongs to the platform: the gateway may insert into and read its two tables,
nothing else.

- `audit.events`, the audit trail: an entry has `kind`, `tenant`, `correlation_id`, `at` (business
  time), `detail` (shown to the tenant), `internal` (operators only) and `fields` (its shape).
- `audit.access`, the access records (ADR 0010): one per routed request, kept 14 days.

## Business time

Token expiry, limiter refill, `Retry-After` and audit timestamps come from the house clock (ADR
0007). Workstations and tests run it manually (`GK_CLOCK=manual`), starting at
2026-03-02T09:00:00Z.

## Around the gateway

The console (`crates/gk-console`), the meter (`crates/gk-meter`) and the audit export
(`crates/gk-audit-export`) read the same database; none of them is in the release build. Past
incidents are in `docs/postmortems/`.
