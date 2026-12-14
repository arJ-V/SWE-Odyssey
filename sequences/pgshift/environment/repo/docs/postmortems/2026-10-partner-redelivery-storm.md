# Postmortem: a slow partner endpoint received every event many times (October 2026)

## Summary

In the second week of the partner feed's pilot, one partner's point-of-sale endpoint began taking 12 to 15
seconds to answer, because its own database was being upgraded. It processed each event and answered 200, but
only after the feed's read timeout (`PartnerEvents::Delivery::READ_TIMEOUT`, 10 seconds) had already given up.
The feed counted every delivery as failed and sent it again on the backoff schedule, so the partner received
each event up to six times. Its till system did not yet deduplicate by event id and booked the same incoming
stock several times.

## Timeline (UTC)

- 09:10 The partner's upgrade starts; their endpoint slows down.
- 09:12 First delivery attempts end in `Net::ReadTimeout` (`partner_deliveries.error`).
- 10:40 The partner's support desk reports duplicated deliveries in their stock system.
- 10:55 The endpoint is paused from the console (`POST /staff/partner_endpoints/:id/pause`); events queue.
- 11:30 The partner confirms their upgrade is finished and adds deduplication by event id.
- 11:45 The endpoint is resumed; the queued events go in order, once each.

## Why

- A timeout is not a failure of the receiver, only of our wait. An at-least-once feed always sends some events
  twice; the volume here came from a receiver that was consistently slower than our timeout.
- The pilot's partner contract said events "may repeat" but did not say what to key on.
- Nothing showed an endpoint whose attempts all failed with timeouts while the partner was evidently up.

## What went well

- Events of one endpoint are claimed oldest first (`PartnerEvents::Claims`), so the partner never received
  them out of order, even when repeated.
- Pausing an endpoint stopped the repeats at once and lost nothing.

## Actions

- The partner contract (`tools/partner-mock/README.md`, "Be idempotent on `id`" and "Answer 2xx quickly";
  `docs/api-staff.md`, "Partner events") says: deduplicate on the event's `id`; answer once the event is stored and
  process afterwards.
- The mock partner is idempotent on the event id, so our own tests exercise a correct receiver
  (`tools/partner-mock/server.rb`).
- `GET /staff/partner_endpoints/stats` (`PartnerEvents::Stats`) shows each endpoint's success rate and
  latency over a window, and `bin/rails partner_events:status` what is pending and failing; runbook
  `partner-feed.md` covers "the partner says they got it twice".
- Backoff gained jitter, so endpoints recovering together are not all retried in the same second
  (`app/services/partner_events/backoff.rb`).

## Lessons

At-least-once is a promise both sides must design for. Write the receiver's half of the contract down before
the first partner goes live.
