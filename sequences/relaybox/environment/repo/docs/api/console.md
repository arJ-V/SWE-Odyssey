# Console

`api/relay/v1/console.proto`. Console: the operator console's API (ADR 0011). Operators manage plans, tenants' dispatch quotas, expedite lanes (ADR 0014) and per-endpoint breaker policies (ADR 0015). Every write records its change in the outbox. `relayctl plans`, `relayctl quotas`, `relayctl dispatch expedite` and `relayctl breaker policy` call it.

The operator console (ADR 0011): plans, quotas, expedite lanes, breaker policies, tenants and API
keys. Platform keys only. Every write is recorded in the outbox, so `relayctl ... history` and the
audit trail say who changed what. `relayctl plans`, `quotas`, `dispatch expedite`, `breaker policy`,
`tenants` and `keys` call it.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`ListPlans`](#listplans) | `tenants:admin` | no | no |
| [`CreatePlan`](#createplan) | `tenants:admin` | yes | no |
| [`ListQuotas`](#listquotas) | `tenants:admin` | no | no |
| [`SetQuota`](#setquota) | `tenants:admin` | yes | no |
| [`ExpediteTenant`](#expeditetenant) | `tenants:admin` | yes | no |
| [`ClearExpedite`](#clearexpedite) | `tenants:admin` | yes | no |
| [`GetBreakerPolicy`](#getbreakerpolicy) | `endpoints:read` | no | no |
| [`SetBreakerPolicy`](#setbreakerpolicy) | `endpoints:admin` | yes | no |
| [`ClearBreakerPolicy`](#clearbreakerpolicy) | `endpoints:admin` | yes | no |
| [`ListTenants`](#listtenants) | `tenants:admin` | no | no |
| [`GetTenant`](#gettenant) | `tenants:admin` | no | no |
| [`CreateKey`](#createkey) | `keys:admin` | yes | yes |
| [`ListKeys`](#listkeys) | `keys:admin` | no | no |
| [`SetKeyScopes`](#setkeyscopes) | `keys:admin` | yes | no |
| [`RevokeKey`](#revokekey) | `keys:admin` | yes | no |

## ListPlans

```
rpc ListPlans(ListPlansRequest) returns (ListPlansResponse)
```

Scope `tenants:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ListPlans <<'JSON'
{
  "plans": [
    {
      "name": "Acme Commerce",
      "weight": 4,
      "description": "orders to the warehouse"
    }
  ]
}
JSON
```

## CreatePlan

```
rpc CreatePlan(CreatePlanRequest) returns (Plan)
```

Scope `tenants:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/CreatePlan <<'JSON'
{
  "plan": "pro"
}
JSON
```

## ListQuotas

Every tenant with its plan and its quota (a tenant without a quota row has has_quota false).

```
rpc ListQuotas(ListQuotasRequest) returns (ListQuotasResponse)
```

Scope `tenants:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ListQuotas <<'JSON'
{
  "quotas": [
    {
      "tenant_id": "t-acme",
      "plan": "pro",
      "weight": 4,
      "max_in_flight": 500,
      "expedited_until": "2026-02-27T08:00:00Z"
    }
  ]
}
JSON
```

## SetQuota

```
rpc SetQuota(SetQuotaRequest) returns (TenantQuota)
```

Scope `tenants:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/SetQuota <<'JSON'
{
  "tenant_id": "t-acme",
  "weight": 4,
  "max_in_flight": 500
}
JSON
```

## ExpediteTenant

Serves a tenant's work ahead of the others until expire_time (ADR 0014).

```
rpc ExpediteTenant(ExpediteTenantRequest) returns (TenantQuota)
```

Scope `tenants:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ExpediteTenant <<'JSON'
{
  "tenant_id": "t-acme",
  "expire_time": "2026-02-27T08:00:00Z"
}
JSON
```

## ClearExpedite

```
rpc ClearExpedite(ClearExpediteRequest) returns (TenantQuota)
```

Scope `tenants:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ClearExpedite <<'JSON'
{
  "tenant_id": "t-acme"
}
JSON
```

## GetBreakerPolicy

```
rpc GetBreakerPolicy(GetBreakerPolicyRequest) returns (BreakerPolicy)
```

Scope `endpoints:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/GetBreakerPolicy <<'JSON'
{
  "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d"
}
JSON
```

## SetBreakerPolicy

Overrides which outcome classes count against one endpoint, until a time (ADR 0015).

```
rpc SetBreakerPolicy(SetBreakerPolicyRequest) returns (BreakerPolicy)
```

Scope `endpoints:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/SetBreakerPolicy <<'JSON'
{
  "policy": {
    "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d",
    "trip_on": [
      "server_error",
      "timeout"
    ],
    "until": "2026-02-27T08:00:00Z",
    "note": "Q1 key review"
  }
}
JSON
```

## ClearBreakerPolicy

```
rpc ClearBreakerPolicy(ClearBreakerPolicyRequest) returns (BreakerPolicy)
```

Scope `endpoints:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ClearBreakerPolicy <<'JSON'
{
  "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d"
}
JSON
```

## ListTenants

Tenants as operators see them: plan, quota and key counts (Admin.CreateTenant makes them).

```
rpc ListTenants(ListTenantsRequest) returns (ListTenantsResponse)
```

Scope `tenants:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ListTenants <<'JSON'
{
  "page_size": 50,
  "plan": "pro"
}
JSON
```

## GetTenant

```
rpc GetTenant(GetTenantRequest) returns (ConsoleTenant)
```

Scope `tenants:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/GetTenant <<'JSON'
{
  "tenant_id": "t-acme"
}
JSON
```

## CreateKey

API keys (ADR 0005). The secret is returned once, by CreateKey.

```
rpc CreateKey(CreateKeyRequest) returns (CreatedKey)
```

Scope `keys:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response. The stored response is sealed, since it holds a secret.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/CreateKey <<'JSON'
{
  "tenant_id": "t-acme",
  "scopes": [
    "events:write",
    "deliveries:read"
  ],
  "description": "orders to the warehouse"
}
JSON
```

## ListKeys

```
rpc ListKeys(ListKeysRequest) returns (ListKeysResponse)
```

Scope `keys:admin`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Console/ListKeys <<'JSON'
{
  "tenant_id": "t-acme",
  "include_revoked": false
}
JSON
```

## SetKeyScopes

```
rpc SetKeyScopes(SetKeyScopesRequest) returns (ApiKey)
```

Scope `keys:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/SetKeyScopes <<'JSON'
{
  "key_id": "key-1a2b3c4d5e6f",
  "scopes": [
    "events:write",
    "deliveries:read"
  ],
  "note": "Q1 key review"
}
JSON
```

## RevokeKey

```
rpc RevokeKey(RevokeKeyRequest) returns (ApiKey)
```

Scope `keys:admin`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Console/RevokeKey <<'JSON'
{
  "key_id": "key-1a2b3c4d5e6f",
  "note": "Q1 key review"
}
JSON
```

## Messages

### ListPlansRequest

| Field | Type | Notes |
|---|---|---|
| `plans` | repeated [Plan](#plan) |  |

### Plan

A plan tenants are on; its weight is the tenant's dispatch weight (ADR 0002).

| Field | Type | Notes |
|---|---|---|
| `name` | string |  |
| `weight` | int32 |  |
| `description` | string |  |
| `create_time` | Timestamp |  |

### CreatePlanRequest

| Field | Type | Notes |
|---|---|---|
| `plan` | [Plan](#plan) |  |

### ListQuotasRequest

| Field | Type | Notes |
|---|---|---|
| `quotas` | repeated [TenantQuota](#tenantquota) |  |

### TenantQuota

A tenant's share of dispatching (ADR 0002) and its expedite lane (ADR 0014).

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `plan` | string |  |
| `has_quota` | bool |  |
| `weight` | int32 |  |
| `max_in_flight` | int32 |  |
| `expedited_until` | Timestamp | Set while the tenant is expedited (platform time). |
| `update_time` | Timestamp |  |

### SetQuotaRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `weight` | int32 |  |
| `max_in_flight` | int32 |  |

### ExpediteTenantRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `expire_time` | Timestamp |  |

### ClearExpediteRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |

### GetBreakerPolicyRequest

| Field | Type | Notes |
|---|---|---|
| `endpoint_id` | string |  |

### BreakerPolicy

An endpoint's breaker policy (ADR 0015): while it applies, trip_on replaces the machine's.

| Field | Type | Notes |
|---|---|---|
| `endpoint_id` | string |  |
| `trip_on` | repeated string | Empty: the endpoint has no policy; the machine's trip_on holds. |
| `until` | Timestamp |  |
| `note` | string |  |
| `set_by` | string |  |
| `set_time` | Timestamp |  |

### SetBreakerPolicyRequest

| Field | Type | Notes |
|---|---|---|
| `policy` | [BreakerPolicy](#breakerpolicy) |  |

### ClearBreakerPolicyRequest

| Field | Type | Notes |
|---|---|---|
| `endpoint_id` | string |  |

### ListTenantsRequest

| Field | Type | Notes |
|---|---|---|
| `page_size` | int32 |  |
| `page_token` | string |  |
| `plan` | string | Only tenants on this plan. |

### ListTenantsResponse

| Field | Type | Notes |
|---|---|---|
| `tenants` | repeated [ConsoleTenant](#consoletenant) |  |
| `next_page_token` | string |  |

### ConsoleTenant

A tenant with what the console knows of it.

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `name` | string |  |
| `plan` | string |  |
| `has_quota` | bool |  |
| `weight` | int32 |  |
| `expedited_until` | Timestamp |  |
| `key_count` | int32 |  |
| `endpoint_count` | int32 |  |
| `create_time` | Timestamp |  |

### GetTenantRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |

### CreateKeyRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `scopes` | repeated string |  |
| `description` | string |  |

### CreatedKey

| Field | Type | Notes |
|---|---|---|
| `key` | [ApiKey](#apikey) |  |
| `secret` | string | **Secret**: in this response only, never returned by a read (ADR 0008). |

### ApiKey

An API key; never its secret.

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string | Empty for an operator key. |
| `scopes` | repeated string |  |
| `description` | string |  |
| `create_time` | Timestamp |  |
| `revoke_time` | Timestamp |  |
| `last_used_time` | Timestamp |  |

### ListKeysRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `include_revoked` | bool |  |

### ListKeysResponse

| Field | Type | Notes |
|---|---|---|
| `keys` | repeated [ApiKey](#apikey) |  |

### SetKeyScopesRequest

| Field | Type | Notes |
|---|---|---|
| `key_id` | string |  |
| `scopes` | repeated string |  |
| `note` | string | Why, for the audit trail. |

### RevokeKeyRequest

| Field | Type | Notes |
|---|---|---|
| `key_id` | string |  |
| `note` | string |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
