# 2026-02: webhook retries in lockstep knocked a pilot customer's receiver over twice

Severity 3 (pilot, staging). Two outages of the customer's receiver, 35 and 50 minutes. Staging, with
two pilot customers' test endpoints.

## What happened

- 10:05. A pilot customer's receiver went down for maintenance its team had announced to its own
  users and not to us.
- 10:05-11:20. Deliveries to it failed. The first version of the delivery queue retried a failed
  message after a fixed visibility timeout, so every message that failed in the same minute came back
  in the same minute, and the number waiting grew with every upload the pilot made.
- 11:20. The receiver came back. Several hundred deliveries arrived within seconds of each other, its
  load balancer shed them, the receiver fell over, and every message failed again at the same time.
- 11:20-12:10. The same thing happened at each retry; by noon the messages had used their attempts and
  sat in the dead-letter queue, and the receiver recovered.
- 12:30. The pilot customer asked for the events it had missed; we replayed them by hand from the
  dead-letter queue, and they arrived in an order unrelated to when they happened. The customer's
  integration published one asset twice, because two of its events now arrived after a later one.

## Why

- A fixed retry interval synchronises failures: what failed together is retried together.
- Attempts ran out in under an hour, much shorter than a receiver's planned maintenance.
- Nothing slowed down for an endpoint that had been failing for an hour.
- Replays were raw re-sends: a replayed event could not be told from a new one.

## What we changed

- `services/webhooks/queueing.py`: a failed delivery waits `BACKOFF_SEC[attempt - 1]` seconds before
  its next attempt (20 s, 90 s, 10 min, 30 min, 1.5 h, 3 h, 6 h), plus up to a tenth more at random, so
  that a receiver that was down for everyone is not retried by everyone at the same second. Eight
  attempts span about eleven hours.
- An endpoint's consecutive failures are counted, and an endpoint that keeps failing is disabled and
  says why (`common/webhook_store.py`); enabling it again resets the count (docs/runbooks/webhooks.md,
  "Retries, dead letters, disabled endpoints").
- Queue messages are pointers (tenant, event, endpoint): the event is read when the message is
  handled, so a replay or a redrive delivers the event as it was announced, with its own id and time
  (ADR 0026). The `replay` and `redrive` actions of `mv-webhooks`, and `tools/replay_webhooks.py`,
  replace hand re-sends.
- Every delivery carries the event's id and the time it happened, signed (docs/runbooks/webhooks.md,
  "A delivery"), so a receiver can put late events in order and drop ones it has seen. The SDK's
  `signatures.verify` checks the signature and its age (ADR 0024).

## Still open

- A customer's receiver still sees a burst when it comes back after a long outage: the messages that
  waited longest are due at nearly the same time. Spreading them further is not planned while
  endpoints are disabled after repeated failures.
