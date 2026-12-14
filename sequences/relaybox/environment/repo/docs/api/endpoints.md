# Endpoints

`api/relay/v1/endpoints.proto`. Endpoints: where a tenant's webhooks are delivered, and the secret they are signed with.

A tenant's endpoints: where its webhooks go, with the secret they are signed with (docs/signing.md).
The secret is in the response that creates the endpoint and never again.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`CreateEndpoint`](#createendpoint) | `endpoints:write` | yes | yes |
| [`GetEndpoint`](#getendpoint) | `endpoints:read` | no | no |
| [`ListEndpoints`](#listendpoints) | `endpoints:read` | no | no |
| [`UpdateEndpoint`](#updateendpoint) | `endpoints:write` | no | no |

## CreateEndpoint

Creates an endpoint and its signing secret. The secret is in this response only.

```
rpc CreateEndpoint(CreateEndpointRequest) returns (CreateEndpointResponse)
```

Scope `endpoints:write`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response. The stored response is sealed, since it holds a secret.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Endpoints/CreateEndpoint <<'JSON'
{
  "endpoint": {
    "tenant_id": "t-acme",
    "url": "https://hooks.acme.example/relay",
    "retry_tier": "standard",
    "description": "orders to the warehouse",
    "disabled": false
  }
}
JSON
```

## GetEndpoint

```
rpc GetEndpoint(GetEndpointRequest) returns (Endpoint)
```

Scope `endpoints:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Endpoints/GetEndpoint <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## ListEndpoints

```
rpc ListEndpoints(ListEndpointsRequest) returns (ListEndpointsResponse)
```

Scope `endpoints:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Endpoints/ListEndpoints <<'JSON'
{
  "tenant_id": "t-acme",
  "page_size": 50
}
JSON
```

## UpdateEndpoint

```
rpc UpdateEndpoint(UpdateEndpointRequest) returns (Endpoint)
```

Scope `endpoints:write`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Endpoints/UpdateEndpoint <<'JSON'
{
  "endpoint": {
    "tenant_id": "t-acme",
    "url": "https://hooks.acme.example/relay",
    "retry_tier": "standard",
    "description": "orders to the warehouse",
    "disabled": false
  },
  "update_mask": "description"
}
JSON
```

## Messages

### CreateEndpointRequest

| Field | Type | Notes |
|---|---|---|
| `endpoint` | [Endpoint](#endpoint) | tenant_id, url, retry_tier (default "standard") and description. |

### Endpoint

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string |  |
| `url` | string |  |
| `retry_tier` | string | A row of retry_tiers: "standard" or "patient" (ADR 0006). |
| `description` | string |  |
| `disabled` | bool |  |
| `version` | int64 |  |
| `secret_key_id` | string | Names the current signing secret; the secret itself is never returned by a read. |
| `create_time` | Timestamp |  |
| `update_time` | Timestamp |  |

### CreateEndpointResponse

| Field | Type | Notes |
|---|---|---|
| `endpoint` | [Endpoint](#endpoint) |  |
| `secret` | string | The signing secret (whsec_...), returned once. **Secret**: in this response only, never returned by a read (ADR 0008). |

### GetEndpointRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### ListEndpointsRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `page_size` | int32 |  |
| `page_token` | string |  |

### ListEndpointsResponse

| Field | Type | Notes |
|---|---|---|
| `endpoints` | repeated [Endpoint](#endpoint) |  |
| `next_page_token` | string |  |

### UpdateEndpointRequest

| Field | Type | Notes |
|---|---|---|
| `endpoint` | [Endpoint](#endpoint) |  |
| `update_mask` | FieldMask |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
