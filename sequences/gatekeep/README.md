# gatekeep

**Rust API gateway with layered access policies.** Every request passes a fixed chain of steps: path cleanup, authentication, tenant lookup, limits, policy, proxy. Routes, limits and policy bundles (versioned rule files in platform, tenant and route layers) are TOML, deployed into Postgres by `gatectl`. The production database holds what the tree does not: access records, issued tokens, bundles pushed live from the console, and tenant settings. Later tickets reuse earlier contracts: the kept-last-good policy rule, the limit registry, the child-token format, and `retires` for dropping a rule.

The environment runs in Docker; its services run under Docker Compose. The team's command-line tool is `gatectl`.

| Ticket | Title | What it asks |
|---|---|---|
| GK-01 | A broken policy bundle opened everything | Restore tenant isolation; an uncompilable bundle keeps the last good version, is counted, and answers 503 at start-up |
| GK-02 | Rate limits by route tier | Add a `tier_rate` limiter with per-tier rates, 429 `rate_limited`, `Retry-After`, and tenant-visible audit entries |
| GK-03 | Encoded paths slip past route rules | Stop `..%2F` traversal reaching another tenant without breaking any legitimate traffic |
| GK-04 | Child tokens may only narrow | Make child tokens offline, signed attenuations of their parent that can never widen scope, expiry or prefix |
| GK-05 | Retire the Basic-Auth fallback | Remove HTTP Basic everywhere; move each partner report bot to a labelled child token |
| GK-06 | A contractor ran a bulk export | Stop tokens without export permission running bulk exports, without cutting off anyone entitled today |
| GK-07 | Cross-tenant reads | No customer credential may read another customer's data; staff and internal services unchanged |
| GK-08 | Concurrency limits per tenant | Cap each tenant's in-flight requests by plan, unless the customer's contract says otherwise |

Tickets run in this order. Each starts from the environment with the reference changes of the
earlier tickets applied and deployed. `tickets/<ID>/ticket.md` is all the agent is given; the
grader in `tickets/<ID>/tests/` runs against the live environment and is never shown to it.
