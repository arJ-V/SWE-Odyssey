# Runbook: dispatching is paused

Alert: `RelayDispatchPausedLong` (ticket, after 30 min).

`Admin.PauseDispatch` (`relayctl dispatch pause REASON`) stops all dispatching: no delivery is handed
to a worker until `Admin.ResumeDispatch` (ADR 0002). Events are still ingested and fanned out;
deliveries become due and wait. Probes and releases wait too.

## Why it is paused

```sh
relayctl dispatch status      # paused since when, with what reason, by which key
relayctl audit outbox | tail  # the dispatch.paused entry
```

A pause is for a short, deliberate window: a database failover, a NATS maintenance, holding traffic
while a customer fixes something on their side at their request. A pause left on after the window is
a mistake; the alert exists because it has happened.

## Resume

```sh
relayctl dispatch resume
relayctl top                  # dispatches resume within a second; in flight climbs
```

What came due while paused is dispatched in due order, fairly (ADR 0002). A long pause leaves a large
backlog; expect `RelayDueBacklogGrowing` to fire and clear as it drains (docs/runbooks/backlog.md).

## Do not

- Pause to stop one tenant. Pausing stops everyone. To stop one subscription, pause the subscription
  (`Subscriptions.UpdateSubscription` with `paused`, or the portal); to stop sending to one endpoint,
  disable the endpoint.
