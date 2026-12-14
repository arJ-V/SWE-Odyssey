# Runbooks

What to do when something needs a person. Each alert in `deploy/alerts.yaml` names the runbook that
answers it. Start with `relayctl top` and `relayctl status`: most questions are answered there.

| Runbook | When |
|---|---|
| [on-call.md](on-call.md) | the first ten minutes of any page |
| [backlog.md](backlog.md) | due deliveries pile up, or one tenant takes most dispatches (`RelayDueBacklogGrowing`, `RelayOneTenantDominates`) |
| [dispatch-paused.md](dispatch-paused.md) | dispatching was paused and is still paused (`RelayDispatchPausedLong`) |
| [dispatcher-down.md](dispatcher-down.md) | a dispatcher process stopped, or deliveries sit in flight with nobody holding them |
| [endpoint-outage.md](endpoint-outage.md) | a customer's endpoint is failing; breakers open (`RelayManyBreakersOpen`) |
| [change-relay.md](change-relay.md) | the audit trail and workers' caches lag the outbox (`RelayChangeRelayBehind`) |
| [singletons.md](singletons.md) | a lease nobody holds, or work that only one process may do is not running (`RelaySingletonFree`) |
| [replay-jobs.md](replay-jobs.md) | bulk replays and redrives; a job that makes no progress (`RelayReplayJobsStuck`) |
| [imports.md](imports.md) | a tenant's history backfill |
| [metering.md](metering.md) | usage counting, closing days, finance exports (`RelayUsageExportPending`) |
| [audit-export.md](audit-export.md) | a tenant's SIEM stopped acknowledging (`RelayAuditSinkFailing`) |
| [portal.md](portal.md) | the customer portal fails (`RelayPortalErrors`) |
| [key-review.md](key-review.md) | the quarterly API key review; a leaked key |
| [release.md](release.md) | shipping a release |
| [retire-a-path.md](retire-a-path.md) | removing a path data still flows through |
| [local-receivers.md](local-receivers.md) | the development receiver and the platform clock |
| [development.md](development.md) | running the tests, the database tests, and the SDK suites |
| [database-failover.md](database-failover.md) | Postgres failed over |
| [nats-outage.md](nats-outage.md) | NATS is down or degraded |
| [seal-key.md](seal-key.md) | the sealing key: missing, mismatched, exposed |
