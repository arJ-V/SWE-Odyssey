# 2024-10-08: Retry storm on orders-svc

Severity: major (orders reads and writes failing for 47 minutes). Blameless.

## Summary

A slow query in orders-svc pushed its answers past the 2 s it promises the gateway. The gateway
answered those requests 502 `upstream_unavailable`, as designed. Several integrations retried every
502 at once and without limit, so each slow request became three to ten requests, which made
orders-svc slower still. The service recovered only when its team shed load at its own front door.

## Impact

- 09:12 to 09:59 UTC: about 60% of orders and catalog requests answered 502; shipments and order
  writes as well (same service).
- Some order writes timed out at the gateway after orders-svc had accepted them; clients that
  retried those created duplicate orders, which orders-svc's team reconciled with the tenants over
  the following two days.
- Every 502 wrote an `upstream_failure` audit entry for its tenant (ADR 0005). Tenants' audit views
  were flooded: one tenant had 40,000 entries in the hour.

## Timeline (UTC)

- 09:08: orders-svc deploys a change that drops an index on a large table.
- 09:12: orders-svc answers slower than 2 s; gateway 502s begin.
- 09:15: upstream failures page the gateway on-call. orders-svc's on-call is paged at 09:18.
- 09:20: requests to orders-svc through the gateway are at four times the usual rate, from the same
  credentials as before the incident.
- 09:31: on-call proposes raising orders-svc's `timeout_ms` to 10 s; declined (it would hold more
  connections open on a service already overrun, and no client would see an answer sooner).
- 09:44: orders-svc rolls back its change and sheds requests over its own concurrency limit.
- 09:59: answers within 2 s again; 502s stop.

## Why

- The trigger was orders-svc's. The amplification was the clients': they retried immediately, and
  treated a 502 like a transient network error to be hidden from their users.
- Nothing told clients how to retry. The 502 carries no `Retry-After` (the gateway does not know
  when a service will be back), and the API reference did not exist.
- The gateway did not retry, which kept the storm from being worse; it was not written down that it
  never would, and the timeout proposal at 09:31 showed the rule was not obvious.

## What we changed

- ADR 0017: the gateway never retries; no answer is a 502 without `Retry-After`; timeouts are the
  services' contracts and change only by release.
- The API reference (`docs/api/proxy.md`, "Retrying") tells clients how to retry, and that a write
  which timed out may have happened.
- Runbook alerts.md: timeouts are not raised during a page.
- orders-svc's team added the index back with a migration review of their own; not this
  repository's.
