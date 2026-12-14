# 2025-10-28: Webhooks sent twice

**Duration:** 14:05 to 14:50 UTC. **Impact:** 212 webhook deliveries to 31 endpoints were sent
twice. One merchant's integration created a second shipment for 9 orders before it was stopped.

## What happened

- 14:05 EventBridge invoked `ll-webhooks` twice for the same `ll-webhooks-retry` schedule run, less
  than a second apart. Scheduled rules deliver at least once; this was the first time we saw it.
- Both invocations listed the due deliveries (`by_state`), found the same rows, and sent every one.
  Each then wrote its result over the other's.
- 14:31 A merchant reported duplicate `payout.sent` notifications. Support confirmed duplicates
  across endpoints in the delivery log (`attempt_log` showed two attempts at the same second).
- 14:50 Retries were paused by disabling the rule; deliveries were checked by hand until the fix
  shipped the next morning.

## Why

An attempt read a due delivery and sent it. Nothing recorded "this one is mine" before the request
left, so two runs at once each believed they were the only one. The table's writes were plain puts:
the second result silently replaced the first.

## What changed

- An attempt first claims the delivery: a put conditional on the `record_version` it read
  (`services/webhooks/webhook_deliveries.py`, `attempt()`). A run that loses the claim skips the
  delivery and counts it as `busy`; every later change of the delivery is conditional the same way
  (ADR-0025).
- `WebhookAttemptsBusy` is published with every retry run (ADR-0021): a run that keeps losing
  claims shows there.
- `docs/api-webhooks.md` tells merchants that delivery is at least once and to keep the event ids
  they handled. That was true before; it is now the first thing support sends a new integrator.

## What we keep

Every scheduled function assumes it can be started twice for the same run. Its run either has an
identity that makes the second one a no-op, or claims its work item by item.
