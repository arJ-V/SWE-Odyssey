# Security model

## Who can do what

Every call to the API carries a key (ADR 0005). A key has scopes, each opening a set of rpcs
(`api/rpc_registry.yaml`; `relayctl keys scopes-list`). A tenant's key acts only on that tenant's
objects; a platform key acts on any, and some scopes are platform-only (ADR 0011). An rpc without a
registry entry is refused, so a new rpc cannot ship open by accident (`relayctl verify`,
H2-rpc-registry).

The portal takes a tenant's key with `portal:access`, never a platform key (ADR 0019).

## Secrets

| Secret | Where it lives | Shown |
|---|---|---|
| API key secrets | sha256 only (`api_keys.secret_hash`) | once, at creation or roll |
| endpoint signing secrets | sealed (`endpoints.secret_sealed`) | once, at creation |
| audit sink tokens | sealed (`audit_sinks.token_sealed`) | once, at creation |
| stored responses holding a secret | sealed (`idempotency_keys.response_sealed`) | to the same caller with the same request id, for 24 h |
| `RELAY_SEAL_KEY` | the environment only | never |

Sealed values are encrypted with `RELAY_SEAL_KEY` and bound to their table, tenant and row (ADR 0008):
a sealed value copied to another row does not open. `relayctl verify` (C3-sealed) refuses a write to
a sealed column with anything but `sealbox.Seal`'s output.

## What leaves the system

- **Webhooks:** the event body as the producer sent it, and relaybox's headers, signed with the
  endpoint's secret.
- **Audit exports:** each tenant's own changes, with every value under a secret-like name redacted
  (ADR 0013). What an outbox payload records is decided where the change is emitted, and never
  includes a secret or a value a customer may keep a credential in.
- **Usage exports:** counts per tenant and day, to finance (ADR 0012).
- **The portal:** the tenant's own objects; request headers in the attempt viewer are redacted except
  relaybox's own descriptive ones (ADR 0019).
- **Logs:** never a secret, a key or a body. A request's body is logged only as its size.

## Changes are recorded

Every change to configuration is an outbox row in the same transaction as the change (ADR 0001), so
the audit trail is complete by construction; the console records the note an operator gives.
Bookkeeping tables are listed in `db/internal_tables.yaml` and are the only writes without an outbox
row.

## Reporting a vulnerability

security@ (PGP key on the website). We answer within one working day.
