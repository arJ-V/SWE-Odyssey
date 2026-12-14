# ADR 0010: Dispatcher loops

Status: accepted (2025-08).

## Context

The dispatcher is a set of loops over shared rows. With more than one dispatcher process, a loop
that reads rows and then acts on them does the same work once per process.

## Decision

Each loop is registered in `internal/dispatch/loops.go` with a mode:

- **`EveryProcess`**: runs in every dispatcher process. Each step must be a conditional claim that
  only one process can win: `FOR UPDATE SKIP LOCKED`, or an `UPDATE` whose `WHERE` checks the row's
  current state (and acts only when it changed a row).
- **`Singleton`**: runs only in the process that holds the loop's row in `singletons`
  (`pkg/singleton`): a lease on real time, renewed every second, expiring 3 s after the last
  renewal, so another process takes over within seconds when the holder stops. The rows come from
  `db/seed/singletons.sql`; **a singleton without its row is never held, so it never runs**, with no
  error.

A loop acting on shared rows is one or the other. `relayctl status` shows each process's loops and
whether it holds each singleton, and lists the singleton rows and their holders.

## The loops

| Loop | Does | Mode |
|---|---|---|
| `fan_out` | outbox `event.ingested` rows to deliveries | `EveryProcess` |
| `send` | claims due deliveries and hands them to workers (ADR 0002) | `EveryProcess` |
| `sweep` | sends due retries; makes deliveries whose lease expired pending again | `EveryProcess` |
| `change_relay` | outbox rows to `audit_log`, and configuration broadcasts (ADR 0001) | `EveryProcess` |
| `breaker_ticker` | half-open, probe and release (ADR 0004) | `EveryProcess` |
| `legacy_consumer` | bridge events from stream `LEGACY` to deliveries | `EveryProcess` |

## Other processes' leases

Three processes outside the dispatcher do work that must run in one process at a time, and take
the same kind of lease (`pkg/singleton`, a row of `singletons`, the same timings):

| Lease | Process | Work |
|---|---|---|
| `replay_jobs` | `relay-jobs` | runs replay jobs (ADR 0016) |
| `meter` | `relay-meter` | counts, closes and exports usage (ADR 0012) |
| `audit_export` | `relay-audit-export` | ships audit trails to tenants' SIEMs (ADR 0013) |

Each runs two replicas: the standby takes the lease within seconds of the holder stopping and
continues from the work's own record (job items, meter cursors, sinks' acknowledged seq). Their
rows are in `db/seed/singletons.sql` like the loops'.

## Consequences

Scaling the dispatcher out is a change to `deploy/services.yaml`, provided every loop is one of
the two kinds above.
