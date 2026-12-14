# Runbook: leases (singletons)

Alert: `RelaySingletonFree` (ticket): nobody has held a lease for five minutes.

Some work must run in one process at a time. It runs under a lease: a row of `singletons`, held by
one process instance, renewed every second, expiring 3 s after its last renewal (ADR 0010,
`pkg/singleton`). Another process takes over within seconds when the holder stops. Leases use real
time, never the platform clock.

## Look

```sh
relayctl status        # the singleton rows: holder, lease until, renewed when
relayctl top           # the same, with "lease ran out" for a holder that stopped
```

A healthy lease is held by a running instance and renewed within the last second or two. The
instance names (`jobs-1`, `meter-2`, ...) are the processes' `RELAY_INSTANCE`.

## A lease nobody holds

The process that should hold it is not running, or never started. Each lease belongs to one kind of
process (ADR 0010, "Other processes' leases" and the loop table). Start it (`relayctl up`) and check
that it takes the lease within a few seconds.

## A lease held by an instance that is not running

A holder that stopped cleanly releases its lease; one that crashed leaves its row until the lease
runs out, 3 s later, and then any process may take it. `top` shows "lease ran out N ago": the work
resumes as soon as a process asks for the lease.

## Do not

- Release or reassign a lease by hand on a live system. A process that still believes it holds a
  lease keeps working until its next renewal, and two processes doing the same work at once is what
  the lease exists to prevent (for example, an audit batch shipped twice: ADR 0013).
