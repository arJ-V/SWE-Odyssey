# 2024-03-26: The webhooks listing in the admin tier

Severity: minor (no data exposed; integrations degraded for six days). Blameless.

## Summary

The release of 2024-03-20 added the webhooks routes. The read route was written by copying the
`admin` block of `gateway/routes.toml` and changing its prefix and upstream; its tier stayed
`admin`. Integrations that poll their webhook subscriptions met `admin_window`, the operators'
limit of 60 requests a minute per credential, and were refused with 429
`admin_window_exceeded` for most of every minute.

## Impact

- Six days, 2024-03-20 to 2024-03-26. Every tenant whose integration listed its subscriptions more
  than once a second; the busiest saw nine requests in ten refused.
- The refusals were limit entries in each tenant's audit view (ADR 0005), which is how the first
  tenant noticed: hundreds of `admin_window` entries naming a route it had never thought of as
  administrative.
- No write was affected: `webhooks-write` had been written separately, as `standard`.

## Timeline (UTC)

- 03-20 14:05: release with the webhooks routes.
- 03-21 to 03-25: three support tickets about 429s on webhooks, each answered with the limits
  runbook (raise your interval).
- 03-26 09:40: a fourth ticket attaches audit entries; support sees `tier: admin` in their `fields`
  and escalates.
- 03-26 10:15: `webhooks` moved to `standard` (one line), deployed with `--component config`.
  Refusals stop at the next request.

## Why

- The tier was inherited, not chosen. The review read the prefix and upstream, which were new, and
  not the tier, which looked like part of the template.
- The 429s looked like ordinary limiting. The answer said "Too many admin requests", which support
  read as the tenant's console being busy, and the runbook's first step (slow down) was right for
  every other 429 at the time.
- The route's own scope question (only `admin:manage` may write) was answered correctly, which made
  the block look reviewed.

## What we changed

- ADR 0019: a tier is the kind of work, chosen for each route on its own; the description of a
  routes change names the tier and the expected rate.
- Review of a routes change reads `gatectl audit-routes` (tier, limits, policy per route), not the
  TOML diff alone.
- Support's first question on a 429 is which limiter: the audit entry's `fields.limiter` and
  `fields.tier` (ADR 0005) answer it.
