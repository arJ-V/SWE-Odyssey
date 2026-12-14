# 2025-06-17: Receivers rejected signed requests after a clock step

## Summary

For 41 minutes, receivers that check the signature's timestamp rejected most of our requests with
401, because the hosts that sign requests had a wall clock 7 minutes fast after a time-server change.
Requests were retried and none was lost, but 23 tenants' deliveries were delayed by up to an hour
and 3 endpoints' breakers opened.

## Impact

- 18,400 requests answered 401 between 09:12 and 09:53 UTC.
- 23 tenants affected; 3 breakers opened (all closed again by 10:20).
- No delivery died: the longest delay was 63 minutes, within the standard tier's schedule.

## Timeline (UTC)

- 08:55 A configuration change moves the worker hosts to a new time-server pool.
- 09:12 The pool's first server answers 7 minutes ahead; the hosts step their clocks.
- 09:14 `client_error 401` rises on many unrelated endpoints at once.
- 09:31 On-call notices that every failing receiver uses an SDK's timestamp check.
- 09:47 The time-server change is reverted; clocks step back.
- 09:53 401s stop. Retries drain over the next hour.

## What happened

The signature's `t` was then the signing host's wall clock. Receivers reject a timestamp more than
300 s from their own clock (docs/signing.md), so a signer 7 minutes fast fails every receiver that
checks.

## Why it was possible

Business time and machine time were the same clock. Nothing checked that a host's clock agreed with
anything else.

## What went well

- The retry schedule kept every delivery.
- The SDKs' error said "timestamp outside the tolerance", which pointed at clocks quickly.

## What we changed

- The platform clock (ADR 0007): `t` and every other business time come from one clock in the
  database, read by every process. A host's wall clock only times leases and timeouts (real time).
- `relayctl verify` (C1-clock) refuses `time.Now` outside `pkg/clock` and `now()` in SQL.
- Hosts alert when their offset from the time servers exceeds 1 s.

## Open actions

None.
