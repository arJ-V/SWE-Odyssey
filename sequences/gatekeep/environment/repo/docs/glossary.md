# Glossary

The words this repository uses in a sense of its own. Where a term has a decision behind it, the
ADR is named.

**Access record.** One row of `audit.access` per request the proxy listener routes: what was asked,
on which canonical path, by which credential, and what was decided. Kept 14 days. ADR 0010.

**Active key.** The one key of a tenant that signs root tokens issued now. See *verify-only key*.
ADR 0002, ADR 0014.

**Actor.** A credential's identity as services see it in `X-GK-Principal`: `token:<jti>`,
`key:<tenant>/<name>`, `basic:<login>`. `actor_tenant` is that credential's own tenant, who pays.

**Admin listener.** The second listener (`:9901`), for operators and tools. `docs/api/admin.md`.

**Audit entry.** A row of `audit.events`: something that concerned a tenant (a limit refusal, an
upstream failure, a console change). `detail` and `fields` are the tenant's to see; `internal` is
operators' only. ADR 0005.

**Bundle.** A named, versioned set of policy rules in one layer, `policies/<layer>/<name>.v<N>.toml`.
A deployed version never changes. ADR 0003.

**Business time.** The house clock's time, which drives expiry, limits, `Retry-After` and audit
timestamps; manual on workstations. Not the time postmortems are written in. ADR 0007.

**Canonical path.** The one spelling of a request path the gateway decides on and the service
receives. ADR 0004.

**Child.** A token minted from a root token for a narrower use. ADR 0002.

**Console.** The operators' service for production data: tenants, plans, credentials, settings,
emergency pushes (`crates/gk-console`, `docs/console/README.md`). ADR 0011.

**Correlation id.** The id the gateway gives every request, returned in `X-GK-Correlation`, kept on
its access record and audit entries.

**`decided_by`.** The policy bundle and version that decided a request, `<layer>/<name>@<version>`,
as an access record keeps it; not the rule. ADR 0010.

**Deploy.** `bin/gatectl deploy`: schema, seed, config, policies, build, each ending with a
notification. The only way a change reaches production.

**Generation.** The number of the snapshot in force; it moves with every rebuild. 0 means none yet.
ADR 0001, ADR 0018.

**House error.** An error the gateway itself answers, in the one shape of ADR 0006, with a code
from `errors/taxonomy.toml`. An upstream's error is not one (ADR 0017).

**Layer.** One of the three policy levels a request passes: platform, tenant, route. ADR 0003.

**Limiter.** An instance in `gateway/limits.toml` of a kind in the registry, run for the tiers it
lists. ADR 0005.

**Local route.** A route the gateway answers itself (`/healthz`, the child endpoint, the token
endpoint). `crates/gk-gateway/src/router.rs`.

**Lock file.** `Cargo.lock` and `policies/bundles.lock`; with the sum files, never merged by hand.
ADR 0020.

**Plan.** A tenant's product level, which grants scopes (`gk.plan_scopes`). Changing a plan reaches
credentials issued afterwards only.

**Production.** The database a workstation's copy starts from: tenants, credentials, settings,
policy history and access records. The repository describes the code; production holds what
happened. `db/README.md`.

**Pushed version.** A policy bundle version put into production from the console in an
emergency, which the repository may not have yet. ADR 0011.

**Rehearsal.** `gatectl deploy --rehearse`: a release tried on a copy of production. Runbook
local-dev.md.

**Resource tenant.** The tenant a request is about, from the route; not necessarily the
credential's. ADR 0002.

**Root token.** A token issued to a tenant (`gk1.<claims>.<sig>`), by `gatectl token mint` or the
token endpoint. ADR 0002, ADR 0014.

**Scope.** A permission a credential carries, from the catalog in `db/seed/scopes.sql`. A write
route names the scope it needs.

**Slot.** One stage of the stack every request passes: trace, normalize, auth, tenant, limits,
policy, proxy. ADR 0001.

**Snapshot.** Everything a request needs, loaded from the database and swapped in whole. ADR 0001.

**Tier.** The kind of work a route is: standard, bulk, legacy, admin, public. It decides limits and
price. ADR 0019.

**Upstream.** One of the six services behind the gateway, in `gateway/upstreams.toml`.

**Verify-only key.** A rotated-out key: it signs nothing, and still verifies the tokens it signed
until it is retired. ADR 0002, ADR 0014.
