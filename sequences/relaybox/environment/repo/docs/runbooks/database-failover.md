# Runbook: the database failed over

Postgres runs as a primary with a synchronous standby. A failover promotes the standby; the address
`relaybox` processes use (`PGHOST`) follows the primary within seconds.

## What happens by itself

- Every process loses its connections and reconnects. Calls in flight fail: the API answers
  `UNAVAILABLE` (clients retry with the same request id), the dispatcher's claims and the workers'
  attempt records fail and are retried on the next cycle.
- Deliveries a dispatcher had marked in flight before the failover keep their lease; the sweep takes
  back any whose worker never reported, after the lease runs out (ADR 0002).
- Leases (ADR 0010) are renewed against the new primary on the next renewal; a holder that could not
  renew for 3 s loses its lease and takes it again, or another process does.
- The platform clock is a row: it is where it was.

## Look

```sh
relayctl status        # every process up, every lease held
relayctl top           # dispatching resumes; in flight climbs; the change relay catches up
```

Expect a few minutes of `RelayChangeRelayBehind` and a burst of retries. Neither needs action unless it
stays.

## Act

- A process that does not reconnect (its log repeats connection errors to the old address) is
  restarted: `relayctl up` starts what is missing after you stop it.
- If the failover lost the last seconds of writes (asynchronous standby, or a manual promotion),
  receivers may see a few requests again: deliveries whose success was not recorded are sent again.
  That is what receivers' idempotency is for (docs/guides/idempotency.md).
