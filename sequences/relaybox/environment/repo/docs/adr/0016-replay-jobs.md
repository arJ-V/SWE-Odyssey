# ADR 0016: Replay jobs

Status: accepted (2026-02). Code: `internal/replayjobs`, `cmd/relay-jobs`. API:
`Admin.CreateReplayJob`, `GetReplayJob`, `ListReplayJobs`, `CancelReplayJob`. Tool: `relayctl
replay`.

## Context

After a receiver's outage, support re-sent dead deliveries one `Admin.ReplayDelivery` call at a
time from a shell loop. A 40,000-delivery redrive took a day of an engineer's time and twice sent
the same deliveries when the loop was restarted.

## Decision

A replay job sends again every delivery of one endpoint (or one subscription) created in a window,
in the states asked for: `dead` (a redrive, the default), `succeeded` (a re-send of a bad hour), or
both. Deliveries on their way (pending, scheduled, held, in flight) are never part of a job: they
will be sent anyway.

- **The replay rule.** Each delivery is replayed under the rule of ADR 0003, like
  `Admin.ReplayDelivery`: what the subscription would send now, with the endpoint's current URL and
  secret, through the `Sender`, recorded as a `replay` attempt of the delivery. A delivery the
  subscription would not send now is passed over with the reason (subscription deleted or paused,
  endpoint disabled, breaker not closed) and never sent.
- **Once per job.** Every delivery a job handled is an item (`replay_job_items`). A job resumed by
  another process, after a takeover, starts after its last item and never handles a delivery
  twice.
- **Pace.** A job sends at most `RELAY_REPLAY_RATE` requests per second (20), one job at a time, in
  delivery order. A redrive must not become the outage it recovers from.
- **Limits.** A window is at most 31 days, and a job says why it exists (the support case or
  incident).
- **One runner.** `relay-jobs` runs jobs while it holds the `replay_jobs` lease (ADR 0010).

## Alternatives considered

- **A batch `ReplayDeliveries` rpc taking a list of ids.** The caller would still have to find the ids,
  page through them and keep track of what was sent; the server would have to send them inside one call.
- **Requeue dead deliveries to `pending`** (`relayctl deliveries requeue-dead`). It sends them through the
  claim as new attempts, which is right for a short outage of one endpoint, but it changes the deliveries'
  history and cannot re-send succeeded ones. Replay jobs leave the deliveries as they were and record
  each replay as its own attempt.

## Consequences

- The replay rule now has two consumers, the single replay and the job runner, and they send in the
  same way: a change to what a replay is (ADR 0003) changes both.
- A job's progress is its items. `relayctl replay show` and `items` show what was sent and what was
  passed over, and why.
- Replays are billed (ADR 0012, from their attempts) and audited (the job's creation and status
  changes are outbox rows).
