# Events

`api/relay/v1/events.proto`. Events: what product services publish. Each event is delivered to every subscription of its tenant.

Storing events. `Ingest` is the producer's call for live events; `Import` is for history backfills
(ADR 0017), paced per import. A tenant's key ingests for its own tenant.

## Calls

| Call | Scope | Idempotent | Response sealed |
|---|---|---|---|
| [`Ingest`](#ingest) | `events:write` | yes | no |
| [`Import`](#import) | `events:import` | yes | no |

## Ingest

Stores one event and fans it out. Idempotent: send x-relay-request-id (ADR 0005).

```
rpc Ingest(IngestRequest) returns (IngestResponse)
```

Scope `events:write`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Events/Ingest <<'JSON'
{
  "event": {
    "tenant_id": "t-acme",
    "type": "invoice.paid",
    "payload_json": "{\"invoice_id\":\"inv_0042\",\"amount_minor\":4200}",
    "occurred_at": "2026-02-27T08:00:00Z",
    "source": "billing",
    "correlation_id": "corr-7d1e"
  }
}
JSON
```

## Import

History backfills: events stored and fanned out like Ingest's, but paced on their own budget per tenant (ADR 0017). Idempotent per batch: send x-relay-request-id.

```
rpc Import(ImportRequest) returns (ImportResponse)
```

Scope `events:import`. Idempotent: send `x-relay-request-id`; a repeated id within 24 h of platform time gets the stored response.

Example:

```sh
grpcurl -plaintext -H "x-relay-key: $RELAY_KEY" -H "x-relay-request-id: $(uuidgen)" \
  -d @ 127.0.0.1:7400 relay.v1.Events/Import <<'JSON'
{
  "events": [
    {
      "tenant_id": "t-acme",
      "type": "invoice.paid",
      "payload_json": "{\"invoice_id\":\"inv_0042\",\"amount_minor\":4200}",
      "occurred_at": "2026-02-27T08:00:00Z",
      "source": "billing",
      "correlation_id": "corr-7d1e"
    }
  ],
  "import_id": "acme-orders-2025"
}
JSON
```

## Messages

### IngestRequest

| Field | Type | Notes |
|---|---|---|
| `event` | [Event](#event) |  |

### Event

| Field | Type | Notes |
|---|---|---|
| `id` | string | Assigned on ingest. |
| `tenant_id` | string | Taken from the calling key when it belongs to a tenant. |
| `type` | string | Lower-case, dot-separated words: "invoice.paid". |
| `payload_json` | string | The event's JSON body, delivered as is. |
| `occurred_at` | Timestamp | When it happened, as the producer saw it; default: the platform clock at ingest. |
| `ingest_time` | Timestamp |  |
| `source` | string | The producing service, for the audit trail. |
| `correlation_id` | string |  |
| `legacy_source` | string | Set on events that came in through the v0 HTTP bridge ("bridge"). |

### IngestResponse

| Field | Type | Notes |
|---|---|---|
| `event_id` | string |  |

### ImportRequest

| Field | Type | Notes |
|---|---|---|
| `events` | repeated [Event](#event) | At most 500; each with occurred_at set (an import is history). |
| `import_id` | string | The backfill this batch belongs to, for pacing and the audit trail. |

### ImportResponse

| Field | Type | Notes |
|---|---|---|
| `event_ids` | repeated string |  |
| `import_id` | string |  |

## Errors

Calls answer with gRPC status codes and, for invalid arguments, a `BadRequest` detail naming
each field (ADR 0005): `INVALID_ARGUMENT` (a field), `NOT_FOUND` (an object of yours that does not exist),
`PERMISSION_DENIED` (another tenant's object, or a scope the key lacks), `FAILED_PRECONDITION` (a state
that does not allow the call), `RESOURCE_EXHAUSTED` (paced: `RetryInfo` says when to retry),
`UNAUTHENTICATED` (no key, or a revoked one).
