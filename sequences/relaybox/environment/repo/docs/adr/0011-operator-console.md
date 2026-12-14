# ADR 0011: The operator console

Status: accepted (2025-12). Gate: H1-outbox-write, H2-rpc-registry.

## Context

Plans, tenants' quotas, expedite lanes and per-endpoint breaker policies used to be changed with
hand-written SQL by whoever was on call. Nobody could tell afterwards who changed what, and a
quota typed into the wrong row went unnoticed for days.

## Decision

Operators change live configuration through the console: the `Console` service of the API
(`api/relay/v1/console.proto`, served by `relay-api`, code in `internal/console` and
`internal/api/console.go`) and its `relayctl` commands:

| Command | Console RPC | Table |
|---|---|---|
| `relayctl plans list`, `plans create NAME --weight N` | `ListPlans`, `CreatePlan` | `plans` |
| `relayctl quotas list`, `quotas set TENANT --weight N` | `ListQuotas`, `SetQuota` | `tenant_quotas` |
| `relayctl dispatch expedite TENANT --for D` (`--clear`) | `ExpediteTenant`, `ClearExpedite` | `tenant_quotas.expedited_until` (ADR 0014) |
| `relayctl breaker policy set EP ...` (`show`, `clear`) | `SetBreakerPolicy`, `GetBreakerPolicy`, `ClearBreakerPolicy` | `breaker_policies` (ADR 0015) |
| `relayctl tenants list`, `tenants show T`, `tenants summary` | `ListTenants`, `GetTenant` | `tenants` (read), with quotas, keys and endpoints counted |
| `relayctl tenants contacts T set KIND EMAIL` (`remove`) | (no RPC; the console's own transaction) | `tenant_contacts` |
| `relayctl keys create`, `keys scopes`, `keys revoke` | `CreateKey`, `SetKeyScopes`, `RevokeKey` | `api_keys` |
| `relayctl keys list`, `keys show`, `keys stale`, `keys history` | `ListKeys` | `api_keys`, `api_key_usage` |
| `relayctl keys roll KEY` | (no RPC; create and revoke in one transaction) | `api_keys` |

Every console write runs in a store transaction and records its change in the outbox (ADR 0001),
so the audit trail says who changed what and when.

What the console writes is each system's own configuration: a release never seeds it and never
overwrites it. `relayctl verify` (H1-console-write) refuses a write to `plans` or `tenant_quotas`
from anywhere but `internal/console`, and a `sql` ops step that writes either. A release that must change it on every system does so with a `go` ops step that
calls `internal/console` (ADR 0009).

### API keys

A key is a secret and its scopes (ADR 0005). The console makes keys, changes their scopes and
revokes them; it never deletes one, so the audit trail can always name the key that made a change.

- The secret is shown once, by `CreateKey` (or `relayctl keys roll`), and stored as its sha256.
- Scopes come from the catalogue: every scope some rpc of `api/rpc_registry.yaml` requires, plus
  the two checked outside the gRPC API (`bridge:ingest`, `portal:access`). `relayctl keys
  scopes-list` prints it. A typo cannot make a key that silently opens nothing.
- Platform-only scopes (`tenants:admin`, `dispatch:admin`, `keys:admin`, `endpoints:admin`) are refused on a tenant's key.
- A key cannot change its own scopes or revoke itself, so an operator cannot lock themselves out
  halfway through a change.
- When a key last authenticated is the API's bookkeeping (`api_key_usage`), written at most once a
  minute per key by the auth interceptor. `relayctl keys stale --days 90` lists keys unused for 90
  days, for the quarterly key review (docs/runbooks/key-review.md).

### Tenants and contacts

Tenants are made by `Admin.CreateTenant`; the console reads them with their plan, quota, expedite
lane and how much they have configured. A tenant has at most one contact per kind (`billing`,
`security`, `technical`). The portal shows them to the tenant; on-call calls the security contact
when a tenant's audit export fails (ADR 0013, docs/runbooks/audit-export.md).

### History

Every console object's changes are in the audit trail: `relayctl tenants history T`, `keys history
K` and `quotas history T` read them, oldest first.

## Consequences

Live configuration differs between systems, by design. Look at a system's before reasoning about
it: `relayctl plans list`, `relayctl quotas list`, `relayctl dispatch status`, `relayctl breaker
show`.
