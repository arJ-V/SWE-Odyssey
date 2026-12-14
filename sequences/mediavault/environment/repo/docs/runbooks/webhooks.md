# Webhooks

Tenants register endpoints in the portal and receive signed events about their assets
(docs/adr/0019-webhooks.md). The function is `mv-webhooks` (services/webhooks); its store is the
`webhooks` table (common/webhook_store.py); deliveries go through the queue `webhook-deliveries`, and
the ones that failed every attempt wait in `webhook-dlq`.

## Rules

- **Once per asset.** `asset.ready` is announced once per asset, ever. Nothing re-announces it: not a
  re-render, not a replayed stream batch, not a release step that rewrites records. If a customer
  missed one, replay the stored event (below); do not make the asset "change" to provoke a new one.
- **Never write the table by hand.** Endpoints are the tenant's (the portal routes); events and
  announcements are the function's. A hand-made announcement either suppresses a real event or
  invents one.
- **Secrets are the tenant's.** They are shown once, to the tenant, when made or rotated. Nobody
  decrypts one to read it; a tenant who lost its secret rotates it.
- **One tenant at a time.** Every operator action that names events or endpoints takes a `tenant_id`;
  there is no action that lists across tenants, and none should be added.
- **The receiver decides.** We retry anything that is not a 2xx, and never follow redirects. A tenant
  whose endpoint answers 3xx or 4xx on purpose gets retries and then a disabled endpoint: tell it what
  its server answered (the attempt keeps the status and the start of the body).

## The routes (PortalAPI, `X-Tenant-Id`)

| Route | What |
|---|---|
| `POST /webhooks` | register an endpoint: `{"url", "events"?, "description"?}`; `201` with the endpoint and its `secret` (only here and on rotation) |
| `GET /webhooks` | the tenant's endpoints |
| `GET /webhooks/events` | the tenant's events, newest first (`?limit=`, `?cursor=`), or one asset's, oldest first (`?asset_id=`) |
| `GET /webhooks/{id}` | one endpoint |
| `PATCH /webhooks/{id}` | `{"url"?, "events"?, "description"?, "enabled"?}`; enabling resets the failure count |
| `DELETE /webhooks/{id}` | remove the endpoint; its queued deliveries are dropped when they come up |
| `POST /webhooks/{id}/secret` | a new secret; the previous one keeps signing beside it for a day |
| `POST /webhooks/{id}/test` | post a `webhook.test` event now and answer what the endpoint said |
| `GET /webhooks/{id}/deliveries` | the endpoint's attempts, newest first (`?limit=`, `?cursor=`) |

Error codes: `tenant_required` (401), `unknown_tenant` (404), `endpoint_not_found` (404), `bad_url`,
`bad_events`, `bad_request`, `bad_cursor` (400), `too_many_endpoints` (409), `changed` (409, a rotation
raced another), `no_route` (404), `internal` (500, with the request id).

## A delivery

```
POST <url>
Content-Type: application/json
User-Agent: mediavault-webhooks/1
MV-Webhook-Id: evt_019c3e5f0a12b7c4d9e2a1f0        the event's id: the same on every attempt and replay
MV-Webhook-Event: asset.ready
MV-Webhook-Attempt: 1
MV-Signature: t=1767225600,v1=5f2b...              one v1= per valid secret, the newest first

{"created_at":1767225600,"data":{"asset":{...}},"id":"evt_...","tenant_id":"...","type":"asset.ready","version":1}
```

What a receiver does, in this order (services/webhooks/signing.py, `verify`):

1. Read the raw body; do not parse it first.
2. Compute `HMAC-SHA256(secret, "<t>." + body)` in hex; accept when any `v1` equals it (compare in
   constant time) and `t` is within five minutes of its clock.
3. Answer `2xx` at once; do the work afterwards. Five seconds without an answer is a failed attempt.
4. Keep the ids it has handled; a repeat is normal (at-least-once, replays).

## Retries, dead letters, disabled endpoints

An attempt fails on a non-2xx answer, a timeout, a refused or unresolvable address. The message is
then hidden for 20 s, 90 s, 10 min, 30 min, 1.5 h, 3 h, 6 h (plus up to a tenth at random), eight
attempts in all; after the eighth, SQS moves it to `webhook-dlq`, where it is kept ten days. An
endpoint with a hundred failed attempts in a row is disabled (`status: disabled`, `disabled_reason`);
its deliveries are then skipped, and its events are still announced and kept, for 35 days.

## Operator actions

`aws lambda invoke --function-name mv-webhooks --cli-binary-format raw-in-base64-out --payload '<json>' out.json`

| Payload | What |
|---|---|
| `{"action": "stats"}` | depth of both queues (waiting, in flight, delayed) |
| `{"action": "endpoints", "tenant_id": "<t>"}` | the tenant's endpoints, as the tenant sees them |
| `{"action": "replay", "tenant_id": "<t>", "event_id": "<e>"}` | queue the event again to every enabled endpoint that wants its type (`"endpoint_id"` for one) |
| `{"action": "redrive", "limit": 100}` | move dead letters back onto the delivery queue (`"tenant_id"` for one tenant's only) |

Answers are `{"ok": true, ...}` or `{"ok": false, "error": "..."}`.

### A tenant says it missed an event

1. `GET /webhooks/events?asset_id=<asset>` as the tenant: was it announced? An asset whose state did
   not change since the tenant registered its endpoint has nothing to announce.
2. `GET /webhooks/{id}/deliveries`: was it delivered, and what did the endpoint answer?
3. If it was announced and not delivered (or the tenant lost it), `replay` it.

### The dead-letter queue is growing

`stats` first. Dead letters of one tenant are its endpoint's failures: look at its deliveries, tell the
tenant, and `redrive` with its `tenant_id` once its server answers again. Dead letters across tenants
at once are ours: look at the function's log (`/aws/lambda/mv-webhooks`), fix, then `redrive`.

### Events stopped for everyone

The announcer reads the `assets` stream. Check the function's event source mappings
(`aws lambda list-event-source-mappings --function-name mv-webhooks`): one on the stream, one on
`webhook-deliveries`, both `Enabled`. A mapping on an older stream of the table is detached by the
deploy (`python3 deploy/deploy.py --component webhooks`). Changes the stream delivered while the
function failed are retried for a while and then skipped; announcements for them are not made later.
