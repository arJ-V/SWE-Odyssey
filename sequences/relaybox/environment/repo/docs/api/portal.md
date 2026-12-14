# The portal API

`relay-portal` serves the customer dashboard's API over HTTP/JSON on `RELAY_PORTAL_ADDR`
(127.0.0.1:7600). Decision: ADR 0019.

## Authentication

Every route under `/v1` takes one of the tenant's API keys with scope `portal:access`:

```
Authorization: Bearer rk_...
```

A platform key is refused (403). An unknown or revoked key is 401. Each key may make 20 requests a
second, with bursts of 60, per portal process; over that, 429 with `Retry-After` in seconds.

Another tenant's object is always 404, never 403.

## Errors

Errors are `application/problem+json` (RFC 9457):

```json
{"status": 422, "title": "invalid", "field": "url", "detail": "an http(s) URL"}
```

| Status | When |
|---|---|
| 400 | the body is not JSON, or has a field the route does not know |
| 401 | no key, or an unknown or revoked one |
| 403 | a platform key, or a key without `portal:access` |
| 404 | no such object of yours |
| 409 | the object's state does not allow it (a test send to a disabled endpoint) |
| 415 | a body that is not `application/json` |
| 422 | a field is invalid; `field` names it |
| 429 | rate limited; `Retry-After` |

## Paging

Lists answer `{"items": [...], "next_cursor": "..."}`. Send `?cursor=<next_cursor>` for the next
page, with the same filters; `?limit=` is 1 to 100 (25). Cursors are opaque.

## Account

### `GET /v1/me`

```json
{"tenant": "t-acme", "name": "Acme Commerce", "plan": "pro", "endpoints": 4, "subscriptions": 6,
 "contacts": {"security": "soc@acme.example"}, "key_id": "key-1a2b3c4d5e6f", "customer_since": "2025-04-02T00:00:00Z"}
```

### `GET /v1/usage?from=YYYY-MM-DD&to=YYYY-MM-DD`

The tenant's usage per platform day (default: the last 30 days; at most 92). `final` is true once
the day is closed and will not change.

```json
{"items": [{"day": "2026-02-27", "dispatches": 18233, "first_attempts": 17950, "retries": 260,
            "replays": 23, "payload_bytes": 9123311, "final": true}]}
```

### `GET /v1/keys`

The tenant's live keys, never their secrets: `id`, `name`, `scopes`, `created_at`, `last_used_at`.

### `GET /v1/audit-sinks`

The tenant's audit sinks (ADR 0013): `id`, `url`, `format`, `healthy`, `last_error`, `last_ack_at`.

## Endpoints

### `GET /v1/endpoints`

```json
{"items": [{"id": "ep_9f0e...", "url": "https://hooks.acme.example/relay", "description": "orders",
            "retry_tier": "standard", "disabled": false, "version": 3,
            "created_at": "...", "updated_at": "..."}], "next_cursor": "..."}
```

### `POST /v1/endpoints`

```json
{"url": "https://hooks.acme.example/relay", "description": "orders", "retry_tier": "standard"}
```

Answers 201 with `{"endpoint": {...}, "secret": "whsec_..."}`. **The secret is in this answer only**;
store it in the receiver's configuration now. `url` is http(s), at most 2,048 characters, and carries
no credentials (requests are signed: docs/signing.md). `retry_tier` is one of the system's tiers
(`standard`, `patient`; ADR 0006).

### `GET /v1/endpoints/{id}`

The endpoint, without its secret.

### `PATCH /v1/endpoints/{id}`

Any of `url`, `description`, `disabled`; a field left out is not changed. The change is versioned
like one made through the API: workers send with it from the next delivery that carries the new
version.

### `GET /v1/endpoints/{id}/breaker`

```json
{"state": "open", "failures": 0, "consecutive_opens": 2, "opened_at": "...", "next_try_at": "...",
 "held_deliveries": 412, "deliveries_by_state": {"held": 412, "succeeded": 90211, "dead": 3}}
```

While the breaker is not closed, due deliveries are held; the breaker tries again by itself (ADR 0004,
docs/runbooks/endpoint-outage.md).

### `POST /v1/endpoints/{id}/test`

Sends one test request to the endpoint, now, signed with its secret like any request. Optional body:

```json
{"event_type": "order.created", "data": {"order_id": "ord_test"}}
```

The request's body is `{"type": ..., "test": true, "sent_at": ..., "data": ...}`, event type
`relay.test` unless given. Answers what came back:

```json
{"id": 8812, "event_type": "relay.test", "outcome": "ok", "status_code": 204, "duration_ms": 41,
 "sent_at": "..."}
```

A test request is not a delivery: it is not retried, not in the message log, not billed. At most 10
a minute per endpoint (429 over that); a disabled endpoint answers 409.

### `GET /v1/endpoints/{id}/tests`

The latest 20 test requests to the endpoint.

### `GET /v1/endpoints/{id}/health`

The last 24 hours (platform time) of the endpoint's receiver: attempts, how many it accepted, the
success rate, attempts by outcome, the median and 95th percentile answer time, and the latest failure:

```json
{"window": "24h", "attempts": 1820, "accepted": 1790, "success_rate": 0.9835,
 "by_outcome": {"ok": 1790, "server_error": 22, "timeout": 8}, "p50_ms": 48, "p95_ms": 410,
 "last_failure": {"at": "...", "outcome": "timeout", "error": "context deadline exceeded", "delivery_id": "dlv_..."}}
```

### `GET /v1/endpoints/{id}/deliveries?state=`

The endpoint's deliveries, newest first: `id`, `event_id`, `event_type`, `state`, `attempt`,
`last_outcome`, `last_status`, `created_at`. Filter by `state` to list, say, what is held behind an
open breaker or what is dead.

### `GET /v1/event-types`

The event types the tenant sent in the last 30 days, with how many events of each and when each was
first and last seen, most frequent first.

## Subscriptions

### `GET /v1/subscriptions?endpoint_id=`

### `POST /v1/subscriptions`

```json
{"endpoint_id": "ep_9f0e...", "description": "orders to the warehouse", "paused": false}
```

### `GET /v1/subscriptions/{id}`

### `PATCH /v1/subscriptions/{id}`

Any of `endpoint_id` (one of yours), `description`, `paused`.

### `DELETE /v1/subscriptions/{id}`

204. Events ingested from now on get no delivery for it; deliveries it already has go on.

## Messages

### `GET /v1/messages`

The tenant's events, newest first, each with its deliveries. Filters: `type`, `state` (a delivery
state: `pending`, `scheduled`, `in_flight`, `held`, `succeeded`, `dead`), `since` and `until` (RFC
3339, on the ingest time).

```json
{"items": [{"id": "evt_...", "type": "order.paid", "occurred_at": "...", "ingested_at": "...",
            "deliveries": [{"id": "dlv_...", "subscription_id": "sub_...", "endpoint_id": "ep_...",
                            "state": "scheduled", "attempt": 3, "last_outcome": "server_error",
                            "last_status": 503, "next_attempt_at": "..."}]}],
 "next_cursor": "..."}
```

### `GET /v1/messages/{id}`

One event with its `payload` and deliveries.

## The attempt viewer

### `GET /v1/deliveries/{id}`

A delivery and every attempt made of it, with the request each attempt made:

```json
{"id": "dlv_...", "event_id": "evt_...", "event_type": "order.paid", "state": "succeeded",
 "attempts": [{"attempt": 1, "kind": "first", "started_at": "...", "outcome": "server_error",
               "status_code": 503, "duration_ms": 2000,
               "request": {"method": "POST", "url": "https://hooks.acme.example/relay",
                           "headers": [{"name": "Content-Type", "value": "application/json"},
                                       {"name": "X-Relay-Signature", "value": "t=1772442000,v1=[redacted]", "redacted": true}]}}]}
```

Values are shown only for relaybox's own descriptive headers; every other value is `[redacted]` and
the signature keeps only its timestamp (ADR 0008, ADR 0019). `kind` is `first`, `retry`, `probe`,
`release` or `replay`.

## Health

`GET /healthz` (no key): 204 when the database answers, 503 with the error when it does not.
