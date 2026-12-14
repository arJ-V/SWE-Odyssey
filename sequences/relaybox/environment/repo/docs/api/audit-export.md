# AuditExport

`api/relay/v1/audit_export.proto`. AuditExport: shipping a tenant's audit trail to its SIEM (ADR 0013). relay-audit-export reads audit_log in seq order per sink and posts batches; sealed fields are redacted (ADR 0008).

A tenant's SIEM sinks (ADR 0013). The token a SIEM checks is in the response that creates the sink
and never again. `relayctl audit-export` calls it.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`CreateSink`](#createsink) | `audit:write` | yes | yes |
| [`ListSinks`](#listsinks) | `audit:read` | no | no |
| [`GetSink`](#getsink) | `audit:read` | no | no |
| [`DeleteSink`](#deletesink) | `audit:write` | no | no |

## CreateSink

```
rpc CreateSink(CreateSinkRequest) returns (CreatedSink)
```

Scope `audit:write`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response. The stored response is sealed, since it holds a secret.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.AuditExport/CreateSink <<'JSON'
{
  "sink": {
    "tenant_id": "t-acme",
    "url": "https://hooks.acme.example/relay",
    "format": "jsonl",
    "aggregates": [
      "subscription",
      "key"
    ]
  }
}
JSON
```

## ListSinks

```
rpc ListSinks(ListSinksRequest) returns (ListSinksResponse)
```

Scope `audit:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.AuditExport/ListSinks <<'JSON'
{
  "tenant_id": "t-acme"
}
JSON
```

## GetSink

```
rpc GetSink(GetSinkRequest) returns (AuditSink)
```

Scope `audit:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.AuditExport/GetSink <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## DeleteSink

```
rpc DeleteSink(DeleteSinkRequest) returns (AuditSink)
```

Scope `audit:write`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.AuditExport/DeleteSink <<'JSON'
{
  "id": "obj_0123456789abcdef01234567"
}
JSON
```

## Messages

### CreateSinkRequest

| Field | Type | Notes |
|---|---|---|
| `sink` | [AuditSink](#auditsink) |  |

### AuditSink

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `tenant_id` | string |  |
| `url` | string |  |
| `format` | string | "jsonl" or "cef" |
| `aggregates` | repeated string | Only these aggregates (empty: all of the tenant's). |
| `acked_seq` | int64 | The last audit_log seq the SIEM acknowledged. |
| `last_error` | string |  |
| `last_ack_time` | Timestamp |  |
| `create_time` | Timestamp |  |
| `delete_time` | Timestamp |  |

### CreatedSink

| Field | Type | Notes |
|---|---|---|
| `sink` | [AuditSink](#auditsink) |  |
| `token` | string | The token the SIEM checks on every batch (Authorization: Bearer). Returned once. **Secret**: in this response only, never returned by a read (ADR 0008). |

### ListSinksRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |

### ListSinksResponse

| Field | Type | Notes |
|---|---|---|
| `sinks` | repeated [AuditSink](#auditsink) |  |

### GetSinkRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

### DeleteSinkRequest

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
