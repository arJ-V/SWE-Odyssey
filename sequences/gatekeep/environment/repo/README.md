# gatekeep

The API gateway in front of the order platform's internal services (orders, ledger, files, the
tenant console, reports, sync). Tenants' integrations, their consoles and the platform's own
staff reach every service through it. It authenticates each request (root tokens, API keys, and
HTTP Basic for partners' legacy report bots), works out its tenant, applies the route tier's
limits and the policy bundles, and proxies it.

Rust 1.88, Axum 0.8 on Tower and hyper 1, tokio-postgres; Postgres 17 holds configuration,
credentials and the audit trail.

## Layout

| Path | What |
|---|---|
| `crates/gk-core` | Snapshot, request extensions, errors, house clock, audit entries, access records, metrics, paths, database, `TrackedBody` |
| `crates/gk-auth` | Tokens and keys, API keys, Basic logins, the authenticators, principals, child minting |
| `crates/gk-policy` | Bundles, the gateway's policy compiler, the layer engine |
| `crates/gk-limits` | The limiter registry, key kinds, limiter kinds |
| `crates/gk-gateway` | `gatekeep`: listeners, the slot stack, the proxy, the admin API |
| `crates/gk-devupstream` | Imitations of the six upstream services, for development |
| `gateway/` | Slot stack, routes, upstreams, limits, response headers, metrics |
| `errors/taxonomy.toml` | Every error code |
| `policies/` | Policy bundles by layer, `bundles.lock`, `matrix.toml` |
| `db/` | Migrations, the reference seed, a development fixture (`db/README.md`) |
| `gate/` | The release build's pinned inputs and allowlist (platform team's) |
| `tools/` | `gatectl.version` (the platform team's tool); operator scripts |
| `docs/` | `architecture.md`, ADRs (`docs/adr/`), runbooks (`docs/runbooks/`) |
| `crates/gk-console` | The console service (`127.0.0.1:9902`): tenants, plans, credentials, settings, policy status (`docs/console/`) |
| `crates/gk-meter` | Billable usage per tenant and tier from the access records; the finance export (ADR 0012) |
| `crates/gk-audit-export` | Ships tenants' audit entries to their SIEMs, never `internal` (ADR 0013) |
| `sdk/` | Partner SDKs (`sdk/python/gktoken`, `sdk/ts/gktoken`) and their shared vectors (`sdk/vectors/`) |
| `policies/tests/` | Policy test suites per bundle, run by `cargo test -p gk-policy --test policies` (ADR 0015) |
| `deploy/alerts.toml` | Alert rules over the declared metrics (runbook alerts.md) |
| `docs/api/`, `docs/postmortems/`, `docs/glossary.md` | The listeners' reference, past incidents, terms |

## Working on it

`bin/gatectl` runs the platform team's released tool (runbook release.md):

```
bin/gatectl deploy --all     # schema, seed, config, policies, build (or --component <name>)
bin/gatectl up               # run the gateway and the dev upstreams (runbook local-dev.md)
bin/gatectl verify           # the gate: must pass before review
```

Every change ships through `bin/gatectl deploy`. The house rules are in the ADRs, each with the
gate rule that enforces it (`bin/gatectl rules`); start with ADR 0001.

Your database is a copy of production: its tenants, credentials, settings, policy history and 14
days of access records (`db/README.md`, ADR 0010, ADR 0011). `bin/gatectl --help` lists the
console's commands.
