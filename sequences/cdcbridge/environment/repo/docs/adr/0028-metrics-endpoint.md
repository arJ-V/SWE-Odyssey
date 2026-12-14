# ADR 0028: The metrics endpoint: loopback, a free port, and a discovery file

Status: accepted (2026-10)

## Context

ADR 0027 decides what the metrics are. This ADR decides where they are served.

One host runs several bridges. The production bridge runs on the bridge host. Each working tree
an engineer deploys from can run its own (`cdcctl run`), and each rehearsal runs one against its
clone (ADR 0011). A fixed port means the second bridge on a host fails to start. Or, worse, it
starts and serves nothing while the scraper reads the first bridge's page and believes it.

The endpoint also must not become a way into the warehouse. The admin socket is protected by the
working tree's file permissions (ADR 0021). A listener on a network interface is reachable by
anything that can reach the host.

## Decision

1. **`CDC_METRICS_ADDR` chooses the address.** It is read from the environment or
   `deploy/bridge.env`. The value is `host:port`, or `off`. The default is `127.0.0.1:0`: the
   loopback interface and a port the kernel picks.
2. **The bound address is written down.** The bridge writes the address it actually bound to
   `.cdc/metrics.addr` and removes it on a clean stop. `cdcctl metrics` reads the file to find the
   running bridge of its working tree (`MetricsEndpoint`). A scraper that needs a fixed port is
   given one in its host's environment. The production bridge host sets one; working trees and
   rehearsals do not.
3. **Two paths, read only.** `GET /metrics` serves the text format. `GET /healthz` answers `ok`
   while the process serves. Nothing else is served, and nothing accepts a body.
4. **Collection is rate-limited.** One collection at most every five seconds (`MetricsServer.kt`).
   Requests in between get the last page. One thread serves requests, one at a time. A scraper
   polling quickly costs the applier no more than an operator running `cdcctl status`.
5. **The endpoint reads committed state on its own connection.** It reads the warehouse through
   an `AdminHandler` of its own, a duplicate of the bridge's connection that sees committed
   batches only (ADR 0021, rule 4). It never reads on the applier's connection, and it never
   writes the warehouse or the source.
6. **The endpoint never stops the stream.** A port that cannot be bound is logged, and the
   bridge streams on without metrics. A collection that throws answers 500 with the first line of
   the error, and the next request tries again. Watching the bridge must never be the reason it
   stops.

The endpoint is started and stopped with the stream by `BridgeObservers.kt` (`modules/app`),
together with the stop report (ADR 0029).

## Consequences

- On the bridge host, the scraper's target is the fixed address in that host's environment. On a
  workstation, `cdcctl metrics` finds the tree's bridge, and `cdcctl metrics --from URL` reads any
  other endpoint.
- A stale `.cdc/metrics.addr` (a bridge killed outright) points at a port nobody serves.
  `cdcctl metrics` goes by the pid file, not by the address file: with no live bridge it collects
  locally, read-only, and reports `cdc_bridge_up 0`.
- Binding to anything other than loopback is a decision for the bridge host's configuration,
  reviewed with the platform team, never a default in the tree.
