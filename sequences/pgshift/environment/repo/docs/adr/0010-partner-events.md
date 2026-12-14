# ADR 0010: Partner order events through an outbox

Status: accepted, October 2026 (shifts 0037-partner-events and 0038-partner-deliveries)

## Context

Customers whose stores run a point-of-sale system asked to hear about their orders as they change rather
than poll `GET /orders`. Polling is load on the API for little news, and a partner polling hourly hears of a
shipped order up to an hour late. Sending a webhook from inside the request that changes an order would tie
the order's transaction to a partner's network, and a failed send would either lose the event or fail the
order.

## Decision

- **An outbox in the order's transaction.** `PartnerEvents::Recorder`
  (`app/services/partner_events/recorder.rb`, hooked to every order save by
  `config/initializers/partner_events.rb`) writes an `order_events` row (`app/models/order_event.rb`) in the
  same transaction as the change, for customers with an active endpoint that takes the event's type. If the
  order's change rolls back, so does its event.
- **Writes that skip callbacks are reconciled.** `Orders::BulkCancel` and `Orders::Reprice` change orders
  without callbacks (house convention C6). `PartnerEvents::Reconcile`
  (`app/services/partner_events/reconcile.rb`, `PartnerEventsReconcileJob`) compares recently updated orders
  with the last event each partner was told and records the missing one.
- **A separate feed process delivers.** `bin/partner-feed` (`PartnerEvents::Feed`,
  `app/services/partner_events/feed.rb`) wakes on `NOTIFY order_events`, sent at commit, and polls as well, so
  a missed notification only delays a delivery. `LISTEN` belongs to a database session, so the feed keeps one
  connection for its whole life and runs with the worker's environment from `config/processes.yml`; it checks
  at start that a notification from another connection reaches it, and stops otherwise
  (`bin/partner-feed --check` is the operator's health check).
- **In order per endpoint, claimed without a held transaction.** `PartnerEvents::Claims`
  (`app/services/partner_events/claims.rb`) offers each endpoint's oldest pending event only, claimed by one
  `UPDATE` with a lapse (`CLAIM_FOR`), so a feed that dies mid-send hands its events to another.
- **Retries back off.** `PartnerEvents::Backoff` (`app/services/partner_events/backoff.rb`): 30 seconds, then
  1, 5, 15 and 30 minutes, then hourly, with jitter, up to `OrderEvent::MAX_ATTEMPTS`; the event is then
  `dead` until staff send it again. An endpoint that answers 410 Gone is paused at once, and one that keeps
  failing is listed by `bin/partner-feed --check` (`app/models/partner_endpoint.rb`).
- **Pull as well as push.** A partner can read its own events after a cursor with its customer key
  (`GET /partner_events`, `app/controllers/api/v1/partner_events_controller.rb`), to catch up after an
  outage on its side without staff.
- **Signed deliveries.** `X-Crateline-Signature: t=<unix seconds>,v1=<HMAC-SHA256>` over `"<t>.<body>"` with the
  endpoint's secret (`app/services/partner_events/signature.rb`); partners refuse a request older than five
  minutes. A rotated secret is used at once; there is no overlap window.
- **A payload contract of its own.** `PartnerEvents::Payload` (`app/services/partner_events/payload.rb`) is
  versioned (`VERSION`, `"2026-09"`) and is not the API's serializer: a field added to the API reaches partners
  only when it is added here, under a new version if it changes a field's meaning.
- **Retention.** Delivered events are kept 90 days and attempts 30 (`PartnerEvents::Pruner`, nightly).
- **Not audited.** `order_events` and `partner_deliveries` are delivery bookkeeping; the order's own changes
  are in the audit trail (ADR 0005), and the outbox is not listed in `db/audited_tables.yml`.

## Consequences

- An order change and its event commit together; a partner may receive an event twice (a claim that lapsed
  during a slow send) and must treat the event id as the key. `docs/api-staff.md` says so.
- A partner that is down for a day loses nothing: its events wait, in order, and staff can redeliver a range
  (`POST /staff/partner_endpoints/:id/redeliver`, `bin/rails partner_events:redeliver`).
- Locally, `tools/partner-mock/` is a partner that checks signatures and is idempotent on the event id, as a
  partner must be; its `README.md` is the partner contract. Runbook `partner-feed.md`.
