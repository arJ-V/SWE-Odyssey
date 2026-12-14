# Architecture

## Components

| Process | Listens | Does |
|---|---|---|
| `relay-api` | gRPC `127.0.0.1:7400` | The API (below). Writes configuration and events. |
| `relay-dispatcher` | - | Turns events into deliveries, decides what is sent next, hands jobs to the workers, runs the breaker ticker. Its work is a set of loops (ADR 0010). |
| `relay-worker` | - | Sends deliveries: signs, POSTs, records the attempt, schedules the retry, reports to the endpoint's breaker. |
| `relay-bridge` | HTTP `127.0.0.1:8088` | The v0 ingest API, for callers not yet on gRPC (Legacy ingest). |
| `billing-sim` | HTTP `127.0.0.1:8099` | The billing service's emitter of invoice events for tenant `t-billing`. |
| `relay-mockrx` | HTTP `127.0.0.1:9090`, control `9091` | Development only: the receiver every development endpoint points at. |
| `relay-portal` | HTTP `127.0.0.1:7600` | The customer portal's API (ADR 0019, docs/api/portal.md). |
| `relay-jobs` | - | Replay jobs (ADR 0016) and housekeeping, under the `replay_jobs` lease. |
| `relay-meter` | - | Counts what tenants are billed for, closes days, exports them to finance (ADR 0012), under the `meter` lease. |
| `relay-audit-export` | - | Ships tenants' audit trails to their SIEMs (ADR 0013), under the `audit_export` lease. |
| `relay-exporter` | HTTP `127.0.0.1:9464` | Database-side metrics for Prometheus (ADR 0018). |

`deploy/services.yaml` says how many processes of each run; each is its own process with its
own `RELAY_INSTANCE`. Postgres holds all state; NATS carries delivery jobs (stream `DELIVER`), the
bridge's events (stream `LEGACY`) and configuration broadcasts (core subjects
`relay.changes.<kind>`).

## An event's way

1. A product service calls `Events.Ingest`. In one transaction the event is stored and its
   `event.ingested` row is written to the outbox (ADR 0001).
2. The dispatcher's fan-out claims outbox rows and makes one delivery per live subscription of
   the tenant, stamped with the subscription's and endpoint's configuration versions.
3. The send loop claims due deliveries (ADR 0002), marks them in flight, appends to the dispatch
   log and publishes one job per delivery on `relay.deliver.<tenant>`.
4. A worker takes the job, loads the endpoint and subscription (reloading anything older than the
   job's versions), signs and sends the request (docs/signing.md), and records the attempt.
5. Success ends the delivery. A failure schedules the next attempt (ADR 0006) or ends it as
   dead, and counts against the endpoint's breaker (ADR 0004). Due retries are picked up by the
   dispatcher's sweep.

The change relay copies every outbox row into the audit trail (`Admin.ListAuditEntries`) and
broadcasts configuration changes.

## API

`api/relay/v1`, package `relay.v1`. Every call carries a key in `x-relay-key`; what each rpc
needs is in `api/rpc_registry.yaml` (ADR 0005).

| Service | rpcs |
|---|---|
| `Subscriptions` | `CreateSubscription`, `GetSubscription`, `ListSubscriptions`, `UpdateSubscription`, `DeleteSubscription` |
| `Endpoints` | `CreateEndpoint` (returns the signing secret, once), `GetEndpoint`, `ListEndpoints`, `UpdateEndpoint` |
| `Events` | `Ingest`, `Import` (history backfills, paced: ADR 0017) |
| `Admin` | `CreateTenant`, `GetDelivery`, `ListDeliveries`, `ReplayDelivery`, `GetBreaker`, `PauseDispatch`, `ResumeDispatch`, `ListAuditEntries`, and replay jobs: `CreateReplayJob`, `GetReplayJob`, `ListReplayJobs`, `CancelReplayJob` (ADR 0016) |
| `Console` | the operator console (ADR 0011): `ListPlans`, `CreatePlan`, `ListQuotas`, `SetQuota`, `ExpediteTenant`, `ClearExpedite`, `GetBreakerPolicy`, `SetBreakerPolicy`, `ClearBreakerPolicy`, `ListTenants`, `GetTenant`, `CreateKey`, `ListKeys`, `SetKeyScopes`, `RevokeKey` |
| `Meter` | `GetUsage`, `ListUsageExports` (ADR 0012) |
| `AuditExport` | `CreateSink`, `ListSinks`, `GetSink`, `DeleteSink` (ADR 0013) |

The full reference, call by call, is docs/api/README.md.

A key that belongs to a tenant acts only on that tenant's objects; platform keys (`key-ops`) name
the tenant in the request.

### Updates

`Update*` rpcs take the object and a `google.protobuf.FieldMask` (`update_mask`): only the fields
the mask names change. The paths each rpc accepts are mapped in `internal/api/mask.go`; any other
path is refused with `InvalidArgument` on field `update_mask`.

### Errors

Bad input is `InvalidArgument` with a `google.rpc.BadRequest` whose field violations name each
offending field by its path (`subscription.endpoint_id`, `update_mask`); handlers build them with
`pkg/apierr`. A missing or unknown key is `Unauthenticated`; a key without the rpc's scope, or an
rpc without a registry entry, is `PermissionDenied`.

## Legacy ingest

Before the gRPC API, events came in over HTTP. `relay-bridge` still serves that v0 API:
`POST /v0/events` and `POST /v0/events:batch`, the key in `X-Relay-Key` (scope
`bridge:ingest`), duplicates removed by `Idempotency-Key`. It stores the events without an outbox
row (marked `legacy_source = 'bridge'`) and publishes their ids on stream `LEGACY`; the
dispatcher's legacy consumer makes their deliveries. These events never reach the audit trail
(`relayctl audit outbox` lists them).

The last caller is `billing-sim`: it posts invoice events in batches of 50 with `key-billing`,
and when a call fails it sends the whole batch again with the same `Idempotency-Key`.

## Time

Two clocks: the platform clock for business time (schedules, cooldowns, windows, signatures) and
the host's clock for liveness (leases, timeouts, polling). ADR 0007.

## Where things are decided

| Decision | ADR |
|---|---|
| Outbox, audit trail, versioned configuration | 0001 |
| Dispatching, fairness, delivery states | 0002 |
| Signing, the send path, replays | 0003 |
| Circuit breaker | 0004 |
| API contract: compatibility, registry, idempotency | 0005 |
| Retry schedule | 0006 |
| Time | 0007 |
| Sealed values | 0008 |
| Ops ledger and releases | 0009 |
| Dispatcher loops | 0010 |
| Operator console | 0011 |
| Expedite lanes | 0014 |
| Breaker policies | 0015 |

## Around the core

The core is the way of an event above: outbox, fan-out, claim, send, retry, breaker. Everything else
reads what the core records and never changes how it sends. Each of these is a consumer of a core
contract, and a change to that contract must keep it whole:

| Consumer | Reads | Contract |
|---|---|---|
| metering (`relay-meter`) | `dispatch_log`, replay attempts | what was sent, once per dispatch (ADR 0002) |
| audit export (`relay-audit-export`) | `audit_log` | every change recorded once, without secrets (ADR 0001, ADR 0008) |
| replay jobs (`relay-jobs`) | deliveries, the replay rule | what the subscription would send now (ADR 0003) |
| the portal (`relay-portal`) | events, deliveries, attempts; writes through the store | the store's writes and versions (ADR 0001); what the Sender sends (ADR 0003) |
| imports (`Events.Import`) | | the outbox: an imported event is an ingested one (ADR 0001) |
| the SDKs (`sdk/go`, `sdk/python`, `sdk/ts`) | | the signing format and its vectors (docs/signing.md) |
| metrics (`relay-exporter`, `relayctl top`) | deliveries, breakers, leases, the log | the states and the lease rows (ADR 0002, 0004, 0010) |
