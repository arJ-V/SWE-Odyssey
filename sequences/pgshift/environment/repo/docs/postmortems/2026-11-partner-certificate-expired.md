# Postmortem: a partner's expired TLS certificate paused its order events (November 2026)

## Summary

A partner's endpoint certificate expired on a Saturday. From midnight every delivery to it failed with
`certificate verify failed`, and its events waited in the outbox. The partner's stores did not hear about their
weekend orders until Monday, when the partner renewed the certificate and the waiting events, by then mostly
`dead` after their last attempt, were sent again by staff.

## Timeline (UTC)

- Sat 00:00 The certificate expires. Deliveries start failing; the first event backs off.
- Sat 01:00 `bin/partner-feed --check` starts exiting 1 ("an endpoint has failed for over an hour"). The check
  was run by the deploy pipeline only, not on a schedule, so nobody saw it.
- Sat 07:00 The first events reach `OrderEvent::MAX_ATTEMPTS` and are marked `dead`.
- Mon 08:15 The partner's operations team asks why their tills show no weekend orders.
- Mon 08:30 `partner_events:status` shows the endpoint failing since Saturday with certificate errors; the
  partner is told.
- Mon 09:05 The partner renews the certificate. Staff redeliver the weekend's events from the console
  (`POST /staff/partner_endpoints/:id/redeliver` with the range); all are delivered by 09:12, in order.

## Why

- Certificate expiry on the receiving side is outside our control, and the feed is right to refuse an invalid
  certificate: a delivery carries the customer's orders.
- The health check existed but nothing ran it on a schedule or alerted on it.
- Events died after about seven hours of retries, which is shorter than a weekend.

## What went well

- Nothing was lost: dead events stay until they are sent again (`PartnerEvents::Pruner` keeps them), and a
  range redelivery restores the order of events.
- The partner pull API (`GET /partner_events`) would have let the partner catch up on its own; they have since
  added it to their recovery procedure.

## Actions

- `bin/partner-feed --check` runs every 15 minutes from the scheduler and pages the on-call engineer on exit 1.
- Runbook `partner-feed.md`: "Deliveries fail with certificate errors", including what to tell the partner and
  how to redeliver a range once they are fixed.
- We do not turn off certificate verification for a partner, even on request; the runbook says so.
- Partners are reminded at onboarding to monitor their certificate (runbook `partner-feed.md`, "Onboarding a
  partner").

## Lessons

A health check that nobody runs is documentation. Put every check on a schedule with an owner.
