# Runbook: a dispatcher process stopped

Alert: `RelayInFlightLeasesExpiring` (page), or `relayctl status` shows fewer dispatcher processes
than `deploy/services.yaml` asks for.

## What happens by itself

- A delivery a stopped dispatcher had in flight has a lease (`lease_until`, real time). When the
  lease runs out, the sweep makes the delivery pending again and another dispatcher claims it.
  Nothing is lost; the receiver may see the request again, which is why receivers deduplicate by
  `X-Relay-Delivery` (docs/signing.md).
- Loops that run in every process (ADR 0010) keep running in the others.
- Work that runs under a lease (ADR 0010) is taken over by another process within seconds of the
  holder's lease running out.

## Look

```sh
relayctl status        # which processes run, which loops each runs, the singleton rows and holders
relayctl top           # in flight per process; "oldest lease expired" flags a stopped holder
```

## Act

1. Start the process again (`relayctl up` starts what is missing). If it stops again, read its log
   before restarting it a third time.
2. Check that deliveries it held came back: in `top`, in-flight under the stopped instance falls to
   zero within a minute of its leases running out.
3. If deliveries stay in flight under an instance that is not running for more than a few minutes,
   the sweep is not running anywhere. That is a page for the owning team, with `status` and `top`.
