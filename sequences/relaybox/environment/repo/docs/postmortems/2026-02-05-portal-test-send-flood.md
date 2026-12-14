# 2026-02-05: Test sends used against a customer's receiver

## Summary

A tenant's script called the portal's "send test event" in a loop, sending 52,000 requests in 40
minutes to an endpoint that belonged to the tenant's own customer. That receiver's operator reported
it to us as abuse. Test sends had no limit beyond the portal's per-key rate.

## Impact

- 52,000 unsolicited requests to one third-party receiver.
- No effect on other tenants: test sends do not go through dispatch.

## Timeline (UTC)

- 15:02 The tenant's integration test suite starts calling test sends in a loop.
- 15:40 The receiver's operator emails abuse@.
- 15:52 Support finds the source in the portal's logs and asks the tenant to stop.
- 15:58 The tenant stops the script.

## What happened

The tenant used the portal's test button as a load generator in its own test suite, pointing it at
an endpoint that was its customer's staging receiver.

## Why it was possible

The per-key rate limit (20 per second) is meant for dashboards and was far above what test sends
need. Nothing tied the number of test requests to the endpoint they went to.

## What we changed

- At most 10 test sends a minute per endpoint (ADR 0019).
- Every test send is recorded with the key that made it (`portal_test_sends`), and the endpoint's
  page lists the latest.

## Open actions

None.
