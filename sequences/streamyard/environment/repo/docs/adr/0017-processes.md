# ADR 0017: Processes

Status: accepted (2026-03). Changelog at the end.

## Context

Each of our processes used to start in its own way: some read flags, some the environment, some
both; some logged text and some JSON; one exited 0 after a fatal error, so nothing noticed it had
stopped. On call had to learn each one. Every process needs the same few things: an identity, a
log, a way to stop, its place in `deploy/services.yaml`, and the clients it uses.

## Decision

1. **One process, one `main`.** A long-running process is a `cmd/<name>/main.go` and an entry in
   `deploy/services.yaml` (name, `cmd`, group and topics for a consumer, `replicas`, `env`, a
   one-line `doc`). A command that runs and exits (`sy-finance-export`, `sy-ops`, `sy-gen`,
   `streamctl`) has a `main` but no entry. `internal/procs/procs_test.go` checks that every entry
   has its `cmd`.
2. **Every process starts through `procs.Main(name, fn)`** (`internal/procs`). It:
   - logs JSON to standard error with `service` and, when `streamctl up` started it, `instance`
     (ADR 0018);
   - sets `SY_SERVICE`, so the Postgres pool's `application_name` is the service's name
     (`pkg/pg`) and `pg_stat_activity` says who holds a connection;
   - serves metrics when `SY_METRICS_ADDR` is set (ADR 0013, 0022);
   - reads the process's entry in `deploy/services.yaml` (a command without one logs a warning
     and goes on);
   - gives `fn` a context cancelled by SIGTERM or SIGINT;
   - exits 1, with a last `exiting` log line and one line on standard error, when `fn` returns an
     error before the context ends; logs `stopped` and exits 0 otherwise.
3. **A process opens only what it uses**, through the `procs.App` it is given: `OpenPool(ctx, n)`,
   `OpenRegistry()`, `LoadDirectory(ctx)`, `DeadLetters()`. Nothing builds a Kafka client, a pool or
   a registry client of its own outside `pkg/kafkax`, `pkg/pg` and `pkg/registry`.
4. **Pools are small and stated.** The `n` of `OpenPool` is the most connections the process may
   hold at once, written in its `main`. A consumer's partition workers take a connection only
   while they write, so a pool smaller than the partition count makes a worker wait its turn,
   which is bounded and harmless; the read API is sized for its HTTP concurrency (ADR 0020). The
   sum over every service and replica stays a small fraction of the server's connection limit,
   because a sandbox runs a second set of the same processes against the same server.
5. **Stopping is always safe.** `streamctl down` sends SIGTERM, waits five seconds and then sends
   SIGKILL; a crash is the same as a SIGKILL. A process must be correct when stopped at any point:
   that is what commit-after-write and idempotent sinks are for (ADR 0002). Nothing a process does
   on its way out may be needed for correctness.
6. **Configuration is the environment.** A process reads `SY_` settings (ADR 0026), the
   platform's credentials (ADR 0014) and the repository files under `SY_REPO` (`deploy/`,
   `topics/`, `schemas/`). It takes no flags, except commands that run once (`--day` and friends).

`streamctl up` starts every replica of every entry from `build/<cmd>` with `SY_REPO`,
`SY_INSTANCE` (`<service>.<n>`) and the entry's `env`, logging to `var/log/<service>.<n>.log`
(docs/services/README.md).

## Consequences

- One reading of a log works for every process; `exiting` is always the last line of a failure.
- A process that hangs on SIGTERM is killed after five seconds; slow shutdown work is lost, by
  design.

## Changelog

- 2026-03: first version.
- 2026-05: `SY_SERVICE` and the pool's `application_name` (point 2).
- 2026-08: `doctor`'s process checks.
