# Runbook: NATS is down or degraded

NATS carries delivery jobs (stream `DELIVER`), the bridge's events (stream `LEGACY`) and configuration
broadcasts. Postgres holds every fact; NATS only carries work between processes.

## What happens

- Dispatchers cannot publish jobs: claims roll back with their dispatch log rows, nothing is sent, and
  due deliveries wait. The due-backlog alert fires within minutes.
- Workers finish what they hold and then idle.
- The API keeps storing events (they are in Postgres); fan-out keeps making deliveries.
- Broadcasts are lost; workers reload configuration by version when a job carries a newer one, so
  nothing is sent with stale configuration (ADR 0001).

## Look

```sh
relayctl nats streams     # every stream and consumer; errors if the server does not answer
relayctl top              # dispatching stopped? in flight draining?
```

## Act

1. Restore NATS (its own runbook). JetStream recovers its streams from disk.
2. Check the streams match the release: `relayctl nats streams` against `deploy/nats/streams.yaml`. A
   stream lost entirely is created again by `relayctl deploy --component streams`; jobs it carried are
   lost, and the deliveries behind them are taken back by the sweep when their leases run out.
3. Watch the backlog drain (docs/runbooks/backlog.md). Do not pause dispatching while NATS recovers:
   claims already fail safely.
