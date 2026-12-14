# Runbook: the partner feed

The feed (`bin/partner-feed`, ADR 0010) delivers order events from the `order_events` outbox to partners'
endpoints. It runs beside the worker, with the worker's environment.

## Is it working?

1. `bin/partner-feed --check`: exits 0 when the feed's connection receives its own `NOTIFY` and no endpoint has
   failed for over an hour; otherwise it says which.
2. `bin/rails partner_events:status`: per endpoint, pending and dead events, failing since, last delivery.
3. `GET /staff/partner_endpoints/stats`: success rate and latency per endpoint over the last week.

A backlog that is all on one endpoint is that partner's problem; a backlog on every endpoint is ours.

## The feed stopped at start

It logs `LISTEN order_events did not receive its own check` and exits when its connection cannot receive
notifications. Start it with the worker's environment from `config/processes.yml`, unchanged. Do not run it
with `--once` in a loop instead: polling alone delays every delivery.

## Deliveries fail for one partner

Look at the endpoint's last attempts: `GET /staff/order_events?partner_endpoint_id=<id>` or
`partner_deliveries.error`.

- **Timeouts** (`Net::ReadTimeout`): the partner is slow. Events are retried on the backoff schedule; tell the
  partner that it must answer once it has stored the event (postmortem `2026-10-partner-redelivery-storm.md`).
- **Certificate errors** (`certificate verify failed`): the partner's certificate expired or is wrong. Tell the
  partner; never turn off verification. When they are fixed, redeliver (below). Postmortem
  `2026-11-partner-certificate-expired.md`.
- **410 Gone**: the partner asked us to stop. The endpoint is paused; resume it only when the partner asks.
- **Anything else** (4xx, 5xx): pause the endpoint if the partner asks
  (`POST /staff/partner_endpoints/:id/pause`), and resume it (`.../resume`) when they are ready.

## Redeliver

- One event: `POST /staff/order_events/:id/redeliver`.
- A range: `POST /staff/partner_endpoints/:id/redeliver` with `from` and `to`, or
  `bin/rails 'partner_events:redeliver[ACCOUNT_CODE,FROM,TO,delivered]'` (the last argument also sends events
  already delivered, for a partner that lost its data).
- The partner can also catch up by itself: `GET /api/v1/partner_events?after=<last event id>`.

Events of one endpoint always go in order; a redelivered range goes before newer pending events.

## "The partner says they got it twice"

Expected now and then: delivery is at least once. The event's `id` is the key; the partner contract in
`tools/partner-mock/README.md` says so. If it happens often, look for timeouts (above).

## Writes the outbox missed

Bulk cancels and reprices change orders without callbacks. `PartnerEventsReconcileJob` records the missing
events every few minutes; `bin/rails 'partner_events:reconcile[HOURS]'` runs it by hand over a longer window.

## Onboarding a partner

1. `POST /staff/customers/:id/partner_endpoint` with the URL (https only), or
   `bin/rails 'partner_events:register[ACCOUNT_CODE,URL]'`. The secret is printed once: send it to the partner
   through the account manager, never by email in clear.
2. `POST /staff/partner_endpoints/:id/ping` sends a signed test event; the partner confirms the signature.
3. `POST /staff/partner_endpoints/:id/backfill` sends recent orders' current state, if the partner wants them.
4. Remind the partner: deduplicate on `id`, answer quickly, monitor their certificate.

## Locally

`ruby tools/partner-mock/server.rb --port 4100 --secret <the endpoint's secret>` is a partner that checks
signatures; `--fail-every N` and `--gone` show the feed's retries and pausing. See its `README.md`.
