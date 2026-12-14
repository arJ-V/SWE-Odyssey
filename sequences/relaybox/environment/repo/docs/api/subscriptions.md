# Subscriptions

`api/relay/v1/subscriptions.proto`. Subscriptions: which endpoint receives a tenant's events.

Subscriptions send a tenant's events to one of its endpoints. A change is versioned: workers pick
it up by version (ADR 0001).

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`CreateSubscription`](#createsubscription) | `subscriptions:write` | yes | no |
| [`GetSubscription`](#getsubscription) | `subscriptions:read` | no | no |
| [`ListSubscriptions`](#listsubscriptions) | `subscriptions:read` | no | no |
| [`UpdateSubscription`](#updatesubscription) | `subscriptions:write` | no | no |
| [`DeleteSubscription`](#deletesubscription) | `subscriptions:write` | no | no |

## CreateSubscription

```
rpc CreateSubscription(CreateSubscriptionRequest) returns (Subscription)
```

Scope `subscriptions:write`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Subscriptions/CreateSubscription <<'JSON'
{
  "subscription": {
    "tenant_id": "t-acme",
    "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d",
    "description": "orders to the warehouse",
    "paused": false
  }
}
JSON
```

## GetSubscription

```
rpc GetSubscription(GetSubscriptionRequest) returns (Subscription)
```

Scope `subscriptions:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Subscriptions/GetSubscription <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## ListSubscriptions

```
rpc ListSubscriptions(ListSubscriptionsRequest) returns (ListSubscriptionsResponse)
```

Scope `subscriptions:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Subscriptions/ListSubscriptions <<'JSON'
{
  "tenant_id": "t-acme",
  "page_size": 50
}
JSON
```

## UpdateSubscription

Changes the fields named in update_mask (paths: docs/architecture.md, "Updates").

```
rpc UpdateSubscription(UpdateSubscriptionRequest) returns (Subscription)
```

Scope `subscriptions:write`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Subscriptions/UpdateSubscription <<'JSON'
{
  "subscription": {
    "tenant_id": "t-acme",
    "endpoint_id": "ep_9f0e2c1a7b3d4e5f6a7b8c9d",
    "description": "orders to the warehouse",
    "paused": false
  },
  "update_mask": "description"
}
JSON
```

## DeleteSubscription

```
rpc DeleteSubscription(DeleteSubscriptionRequest) returns (DeleteSubscriptionResponse)
```

Scope `subscriptions:write`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Subscriptions/DeleteSubscription <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## Messages

### CreateSubscriptionRequest

| Field | Type | Notes |
|---|---|---|
| `subscription` | [Subscription](#subscription) | tenant_id, endpoint_id and the settable fields; id, version and times are assigned. |

### Subscription

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string |  |
| `endpoint_id` | string |  |
| `description` | string |  |
| `paused` | bool | A paused subscription gets no deliveries for events ingested while it is paused. |
| `version` | int64 | Bumped by every change to the subscription or to anything that belongs to it (ADR 0001). |
| `create_time` | Timestamp |  |
| `update_time` | Timestamp |  |

### GetSubscriptionRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### ListSubscriptionsRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `page_size` | int32 |  |
| `page_token` | string |  |

### ListSubscriptionsResponse

| Field | Type | Notes |
|---|---|---|
| `subscriptions` | repeated [Subscription](#subscription) |  |
| `next_page_token` | string |  |

### UpdateSubscriptionRequest

| Field | Type | Notes |
|---|---|---|
| `subscription` | [Subscription](#subscription) |  |
| `update_mask` | FieldMask |  |

### DeleteSubscriptionRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### DeleteSubscriptionResponse

No fields.

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
