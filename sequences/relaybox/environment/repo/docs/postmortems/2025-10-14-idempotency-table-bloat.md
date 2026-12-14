# 2025-10-14: API latency from an unbounded idempotency table

## Summary

`Events.Ingest` p99 latency rose from 40 ms to 2.8 s over three weeks, and two tenants' producers
began timing out. The idempotency table (stored responses of idempotent calls) was never pruned and
had grown to 410 million rows; its index no longer fit in memory.

## Impact

- Two tenants' producers retried timeouts, ingesting 1,900 events twice. Because the retries reused
  their request ids, the stored responses meant no duplicate event was made; the producers saw slow
  answers, not wrong ones.
- No delivery was lost or duplicated.

## Timeline (UTC)

- 2025-09-22 p99 begins to rise slowly; below the alert's threshold.
- 2025-10-13 23:00 A tenant reports producer timeouts.
- 2025-10-14 08:10 The idempotency lookup is found in the slow query log.
- 2025-10-14 11:30 Expired rows deleted by hand in batches; p99 back to 45 ms by 13:00.

## What happened

ADR 0005 keeps a stored response for 24 h of platform time. The expiry was checked on read, but
nothing removed expired rows.

## Why it was possible

The table was internal bookkeeping (no outbox row), and nobody owned its size. The latency alert
watched p99 against a fixed threshold, not its trend.

## What we changed

- `relay-jobs` removes expired idempotency rows, 5,000 at a time, every minute (`internal/housekeeping`),
  with an index on `expires_at` to find them.
- A latency alert on the trend of p99, not only its level.
- Every internal table in `db/internal_tables.yaml` has an owner and a size expectation in the
  review checklist.

## Open actions

- Partition the table by day if the sweep's batches grow beyond a second (owner: platform team).
