# Admin

`api/relay/v1/admin.proto`. Admin: tenants, deliveries, breakers and dispatching, for operators and support tooling.

Administration of tenants, deliveries, breakers and dispatching, and replay jobs (ADR 0016). Most
calls take a platform key; a tenant's key acts on its own deliveries and replay jobs.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`CreateTenant`](#createtenant) | `tenants:admin` | yes | no |
| [`GetDelivery`](#getdelivery) | `deliveries:read` | no | no |
| [`ListDeliveries`](#listdeliveries) | `deliveries:read` | no | no |
| [`ReplayDelivery`](#replaydelivery) | `deliveries:replay` | no | no |
| [`GetBreaker`](#getbreaker) | `deliveries:read` | no | no |
| [`PauseDispatch`](#pausedispatch) | `dispatch:admin` | no | no |
| [`ResumeDispatch`](#resumedispatch) | `dispatch:admin` | no | no |
| [`ListAuditEntries`](#listauditentries) | `audit:read` | no | no |
| [`CreateReplayJob`](#createreplayjob) | `deliveries:replay` | yes | no |
| [`GetReplayJob`](#getreplayjob) | `deliveries:read` | no | no |
| [`ListReplayJobs`](#listreplayjobs) | `deliveries:read` | no | no |
| [`CancelReplayJob`](#cancelreplayjob) | `deliveries:replay` | no | no |

## CreateTenant

```
rpc CreateTenant(CreateTenantRequest) returns (Tenant)
```

Scope `tenants:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/CreateTenant <<'JSON'
{
  "tenant": {
    "name": "Acme Commerce",
    "plan": "pro"
  }
}
JSON
```

## GetDelivery

```
rpc GetDelivery(GetDeliveryRequest) returns (Delivery)
```

Scope `deliveries:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/GetDelivery <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## ListDeliveries

```
rpc ListDeliveries(ListDeliveriesRequest) returns (ListDeliveriesResponse)
```

Scope `deliveries:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/ListDeliveries <<'JSON'
{
  "tenant_id": "t-acme",
  "subscription_id": "sub_4c1d2e3f4a5b6c7d8e9f0a1b",
  "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d",
  "state": "DELIVERY_STATE_PENDING",
  "page_size": 50
}
JSON
```

## ReplayDelivery

Sends a past delivery again, now (ADR 0003).

```
rpc ReplayDelivery(ReplayDeliveryRequest) returns (ReplayDeliveryResponse)
```

Scope `deliveries:replay`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/ReplayDelivery <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## GetBreaker

```
rpc GetBreaker(GetBreakerRequest) returns (Breaker)
```

Scope `deliveries:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/GetBreaker <<'JSON'
{
  "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d"
}
JSON
```

## PauseDispatch

Stops dispatching until ResumeDispatch (ADR 0002).

```
rpc PauseDispatch(PauseDispatchRequest) returns (DispatchStatus)
```

Scope `dispatch:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/PauseDispatch <<'JSON'
{
  "reason": "case 4410: receiver outage 08:00-14:30"
}
JSON
```

## ResumeDispatch

```
rpc ResumeDispatch(ResumeDispatchRequest) returns (DispatchStatus)
```

Scope `dispatch:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/ResumeDispatch <<'JSON'
{
  "paused": false,
  "reason": "case 4410: receiver outage 08:00-14:30"
}
JSON
```

## ListAuditEntries

```
rpc ListAuditEntries(ListAuditEntriesRequest) returns (ListAuditEntriesResponse)
```

Scope `audit:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/ListAuditEntries <<'JSON'
{
  "tenant_id": "t-acme",
  "page_size": 50
}
JSON
```

## CreateReplayJob

Bulk replays and dead-letter redrives over a time range (ADR 0016; one delivery: ReplayDelivery).

```
rpc CreateReplayJob(CreateReplayJobRequest) returns (ReplayJob)
```

Scope `deliveries:replay`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/CreateReplayJob <<'JSON'
{
  "job": {
    "tenant_id": "t-acme",
    "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d",
    "subscription_id": "sub_4c1d2e3f4a5b6c7d8e9f0a1b",
    "from_time": "2026-02-27T08:00:00Z",
    "to_time": "2026-02-27T08:00:00Z",
    "states": [
      "dead"
    ],
    "reason": "case 4410: receiver outage 08:00-14:30"
  }
}
JSON
```

## GetReplayJob

```
rpc GetReplayJob(GetReplayJobRequest) returns (ReplayJob)
```

Scope `deliveries:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/GetReplayJob <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## ListReplayJobs

```
rpc ListReplayJobs(ListReplayJobsRequest) returns (ListReplayJobsResponse)
```

Scope `deliveries:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/ListReplayJobs <<'JSON'
{
  "tenant_id": "t-acme",
  "status": "pending",
  "page_size": 50
}
JSON
```

## CancelReplayJob

```
rpc CancelReplayJob(CancelReplayJobRequest) returns (ReplayJob)
```

Scope `deliveries:replay`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Admin/CancelReplayJob <<'JSON'
{
  "id": "obj_0123456789abcdef01234567",
  "reason": "case 4410: receiver outage 08:00-14:30"
}
JSON
```

## Messages

### CreateTenantRequest

| Field | Type | Notes |
|---|---|---|
| `tenant` | [Tenant](#tenant) |  |

### Tenant

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `name` | string |  |
| `plan` | string | One of the plans (Console.ListPlans; ADR 0002: the plan sets the tenant's dispatch weight). |
| `create_time` | Timestamp |  |

### GetDeliveryRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### Delivery

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string |  |
| `event_id` | string |  |
| `event_type` | string |  |
| `subscription_id` | string |  |
| `endpoint_id` | string |  |
| `state` | [DeliveryState](#deliverystate) |  |
| `attempt` | int32 | The number of the attempt being made, or the next one. |
| `next_attempt_time` | Timestamp | When the next attempt is due (platform time). |
| `last_outcome` | string | The outcome class of the last attempt (ok, client_error, rate_limited, server_error, transport_error, timeout). |
| `last_status_code` | int32 |  |
| `create_time` | Timestamp |  |
| `update_time` | Timestamp |  |

### DeliveryState

The state of one delivery (ADR 0002). The database enum delivery_state has the same values.

| Value | Meaning |
|---|---|
| `DELIVERY_STATE_UNSPECIFIED` |  |
| `DELIVERY_STATE_PENDING` |  |
| `DELIVERY_STATE_SCHEDULED` |  |
| `DELIVERY_STATE_IN_FLIGHT` |  |
| `DELIVERY_STATE_SUCCEEDED` |  |
| `DELIVERY_STATE_DEAD` |  |
| `DELIVERY_STATE_HELD` |  |

### ListDeliveriesRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `subscription_id` | string |  |
| `endpoint_id` | string |  |
| `state` | [DeliveryState](#deliverystate) | DELIVERY_STATE_UNSPECIFIED: every state. |
| `page_size` | int32 |  |
| `page_token` | string |  |

### ListDeliveriesResponse

| Field | Type | Notes |
|---|---|---|
| `deliveries` | repeated [Delivery](#delivery) |  |
| `next_page_token` | string |  |

### ReplayDeliveryRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### ReplayDeliveryResponse

| Field | Type | Notes |
|---|---|---|
| `status_code` | int32 |  |
| `outcome` | string |  |

### GetBreakerRequest

| Field | Type | Notes |
|---|---|---|
| `endpoint_id` | string |  |

### Breaker

| Field | Type | Notes |
|---|---|---|
| `endpoint_id` | string |  |
| `state` | [BreakerState](#breakerstate) |  |
| `failures` | int32 |  |
| `consecutive_opens` | int32 |  |
| `opened_at` | Timestamp |  |
| `reopen_at` | Timestamp |  |

### BreakerState

The state of an endpoint's circuit breaker (ADR 0004).

| Value | Meaning |
|---|---|
| `BREAKER_STATE_UNSPECIFIED` |  |
| `BREAKER_STATE_CLOSED` |  |
| `BREAKER_STATE_OPEN` |  |
| `BREAKER_STATE_HALF_OPEN` |  |

### PauseDispatchRequest

| Field | Type | Notes |
|---|---|---|
| `reason` | string |  |

### ResumeDispatchRequest

| Field | Type | Notes |
|---|---|---|
| `paused` | bool |  |
| `reason` | string |  |

### ListAuditEntriesRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `aggregate` | string | "event", "subscription", "endpoint", "tenant" or "dispatch"; empty: all. |
| `aggregate_id` | string |  |
| `page_size` | int32 |  |
| `page_token` | string |  |

### ListAuditEntriesResponse

| Field | Type | Notes |
|---|---|---|
| `entries` | repeated [AuditEntry](#auditentry) |  |
| `next_page_token` | string |  |

### AuditEntry

| Field | Type | Notes |
|---|---|---|
| `seq` | int64 |  |
| `tenant_id` | string |  |
| `kind` | string |  |
| `aggregate` | string |  |
| `aggregate_id` | string |  |
| `payload_json` | string |  |
| `record_time` | Timestamp |  |

### CreateReplayJobRequest

| Field | Type | Notes |
|---|---|---|
| `job` | [ReplayJob](#replayjob) |  |

### ReplayJob

A replay job: every delivery of a subscription (or of every subscription of an endpoint) in a window, in the given states, replayed under the rule of ReplayDelivery (ADR 0003, ADR 0016).

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string |  |
| `endpoint_id` | string |  |
| `subscription_id` | string |  |
| `from_time` | Timestamp |  |
| `to_time` | Timestamp |  |
| `states` | repeated string | "dead", "succeeded" or both; empty means "dead" (a redrive). |
| `status` | string | pending, running, finished, cancelled, failed |
| `matched` | int64 |  |
| `replayed` | int64 |  |
| `reason` | string |  |
| `create_time` | Timestamp |  |
| `finish_time` | Timestamp |  |
| `error` | string |  |

### GetReplayJobRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### ListReplayJobsRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `status` | string |  |
| `page_size` | int32 |  |
| `page_token` | string |  |

### ListReplayJobsResponse

| Field | Type | Notes |
|---|---|---|
| `jobs` | repeated [ReplayJob](#replayjob) |  |
| `next_page_token` | string |  |

### CancelReplayJobRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `reason` | string |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
