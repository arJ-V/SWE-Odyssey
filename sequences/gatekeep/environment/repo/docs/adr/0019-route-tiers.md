# ADR 0019: Route tiers

Status: accepted (2026-02; records the review rule adopted after the webhooks listing of 2024-03,
`docs/postmortems/2024-03-26-webhooks-listing-in-the-admin-tier.md`)

## Context

Every route in `gateway/routes.toml` names a tier. The tier decides which limiter instances run
(`gateway/limits.toml`, ADR 0005), how the request is priced (`crates/gk-meter/rates.toml`, ADR
0012) and how dashboards group traffic. A route's tier is therefore three decisions in one word,
and in March 2024 a route copied from another kept the wrong one.

## Decision

A tier says **what kind of work a request is**, not who may make it:

| Tier | For | Not for |
|---|---|---|
| `standard` | an integration's ordinary reads and writes of one tenant's resources | anything that streams a large body or runs for minutes |
| `bulk` | exports and bulk reads whose answer is a large body, usually streamed (`*-bulk`, `invoices-export`) | a listing that merely pages |
| `legacy` | the legacy report pulls (`/legacy/...`), which take the tenant from the credential | new routes |
| `admin` | the tenant console's API and the gateway's token endpoint: calls people make, a handful a minute | integrations' polling |
| `public` | the few routes that take no credential (`/ping`, `/status`) | anything with tenant data |

Who may make a request is a credential's scopes and the policy layers (ADR 0002, ADR 0003). A write
route's permission is its `scope`; `webhooks-write` is `standard` with `scope = "admin:manage"`,
because managing a webhook is an admin's permission but an integration's kind of work.

Rules:

- A new route's tier is chosen on its own, never inherited from the block it was copied from. The
  change names its tier in the description, with the expected request rate.
- Moving a route between tiers changes its limits and its price at once. It is agreed with finance
  (runbook metering.md, "Changes that reach it") and announced to tenants who call it.
- `gatectl audit-routes` prints every route with its tier, limits and policy; a change to
  `gateway/routes.toml` is reviewed against its output.

## Consequences

- Dashboards and the meter group by tier, so a mis-tiered route shows up there first: as a bulk
  route's traffic among the standard panels, or as refusals of a limiter its callers never meant to
  meet (runbook dashboards.md).
- The local routes have tiers too (`crates/gk-gateway/src/router.rs`, `LOCAL`), so the same limits
  and pricing apply to them; local routes write no access record, so the meter never sees them.
