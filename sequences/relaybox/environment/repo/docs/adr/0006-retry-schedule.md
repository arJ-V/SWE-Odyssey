# ADR 0006: The retry schedule

Status: accepted (2025-03).

## Decision

Retries follow the endpoint's retry tier, a row of `retry_tiers`:

| Tier | Base | Factor | Cap | Attempts |
|---|---|---|---|---|
| `standard` | 10 s | 2 | 1 h | 15 |
| `patient` | 30 min | 16 | 24 h | 15 |

- The delay before attempt n+1, after attempt n failed, is `min(cap, base × factor^(n-1))`,
  multiplied by a random factor in [0.9, 1.1] so retries of a burst do not arrive together.
- A receiver may ask for more time: on a 429 or 503 with `Retry-After` (seconds, or an HTTP date),
  the delay is at least `min(Retry-After, cap)`, and when that is longer than the schedule's delay,
  at most 10% more than it. It never waits longer than the tier's cap.
- 4xx answers other than 408 and 429 are permanent: the delivery is dead after that attempt.
- After the tier's last attempt, the delivery is dead.
- Delays are platform time (ADR 0007): the next attempt is due when the platform clock reaches
  `next_attempt_at`, which `Admin.GetDelivery` reports.

The schedule is `internal/retry`; the outcome classes, `Retry-After` included, are read in
`internal/delivery/outcome.go`; the worker applies the delay when it schedules the attempt.

## History

relay v0 retried every 15 s, doubling to 6 h, 12 times, with no tiers; that schedule is kept in
`internal/legacy/retryv0` only for `relayctl deliveries requeue-dead`, which spreads requeued dead
deliveries out with it.
