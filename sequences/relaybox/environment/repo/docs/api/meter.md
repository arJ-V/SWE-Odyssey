# Meter

`api/relay/v1/meter.proto`. Meter: what each tenant is billed for (ADR 0012). Usage is counted from dispatch_log, one row per tenant and platform day; only what was actually sent counts (ADR 0002). relay-meter closes a day and exports it to finance; `relayctl usage` calls this.

What tenants are billed for (ADR 0012): counted from the dispatch log and replays, per tenant and
platform day. A tenant's key reads its own usage; exports to finance are the platform's.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`GetUsage`](#getusage) | `usage:read` | no | no |
| [`ListUsageExports`](#listusageexports) | `usage:read` | no | no |

## GetUsage

```
rpc GetUsage(GetUsageRequest) returns (GetUsageResponse)
```

Scope `usage:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Meter/GetUsage <<'JSON'
{
  "tenant_id": "t-acme",
  "from_day": "2026-02-01",
  "to_day": "2026-02-28"
}
JSON
```

## ListUsageExports

```
rpc ListUsageExports(ListUsageExportsRequest) returns (ListUsageExportsResponse)
```

Scope `usage:read`.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" \
  -d @ 127.0.0.1:7400 relay.v1.Meter/ListUsageExports <<'JSON'
{
  "from_day": "2026-02-01",
  "to_day": "2026-02-28"
}
JSON
```

## Messages

### GetUsageRequest

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string | Empty: every tenant (operator keys only). |
| `from_day` | string |  |
| `to_day` | string |  |

### GetUsageResponse

| Field | Type | Notes |
|---|---|---|
| `days` | repeated [UsageDay](#usageday) |  |

### UsageDay

One tenant's usage on one platform day (UTC).

| Field | Type | Notes |
|---|---|---|
| `tenant_id` | string |  |
| `day` | string | YYYY-MM-DD |
| `first_attempts` | int64 |  |
| `retries` | int64 |  |
| `replays` | int64 |  |
| `releases` | int64 |  |
| `probes` | int64 |  |
| `payload_bytes` | int64 |  |
| `closed` | bool | The day is closed: no dispatch of it can still be logged, and it may be exported. |

### ListUsageExportsRequest

| Field | Type | Notes |
|---|---|---|
| `from_day` | string |  |
| `to_day` | string |  |

### ListUsageExportsResponse

| Field | Type | Notes |
|---|---|---|
| `exports` | repeated [UsageExport](#usageexport) |  |

### UsageExport

A closed day handed to finance.

| Field | Type | Notes |
|---|---|---|
| `id` | string |  |
| `day` | string |  |
| `tenants` | int32 |  |
| `dispatches` | int64 |  |
| `checksum` | string | sha256 of the exported document, as finance acknowledged it. |
| `export_time` | Timestamp |  |
| `ack_time` | Timestamp |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
