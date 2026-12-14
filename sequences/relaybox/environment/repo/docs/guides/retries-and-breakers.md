# When a receiver fails

## Retries

A delivery your receiver did not accept (408, 429, 5xx, no answer within 2 s) is tried again later,
on your endpoint's retry tier:

| Tier | Waits | Attempts |
|---|---|---|
| `standard` | 10 s, doubling, at most 1 h | 15 |
| `patient` | 30 min, ×16, at most 24 h | 15 |

Waits are jittered. After the last attempt the delivery is dead; it stays in the portal's message log
and can be replayed. A 4xx other than 408 and 429 is final at once: it says you refused the request
itself (a schema error, a deleted object), and sending it again would get the same answer.

Pick `patient` for receivers that are down for hours at a time (batch windows, maintenance at night).

## The breaker

When one of your endpoints fails often, relaybox stops sending to it for a while instead of piling
up failures: its breaker opens. New deliveries wait (held) rather than being tried and failing.

- After a cooldown (30 s, doubling with each consecutive open, at most 10 minutes), relaybox sends
  one held delivery as a probe.
- If the probe succeeds, the breaker closes and the held deliveries are sent, sharing capacity with
  everyone else's.
- If it fails, the breaker opens again for a longer cooldown.

You do nothing: fix the receiver and it recovers by itself within one cooldown. The portal's endpoint
page shows the breaker's state, when it tries next, and how many deliveries are held.

## Slow receivers

A receiver that answers in 1.9 s is not failing, but each request holds a slot for 1.9 s: your
deliveries go out slower than a fast receiver's would. Answer first, work after
([receiving.md](receiving.md)).
