# ADR 0019: tenants are told about their assets by signed webhooks, announced from the catalog

Status: accepted

## Context

Customers' systems need to know when an upload can be used: a newsroom's CMS publishes the clip, a
retailer's catalog shows the picture. Until now they polled `GET /assets/{id}` or the portal's
`/status`, some every second, for every upload, for as long as rendering took. Two customers asked
for a push; a third built one itself by polling our listing every minute and diffing it, and opened a
ticket each time an asset it had seen as `ready` came back as `rendering` after a re-render.

What a customer wants to be told is narrow: an asset is ready to use, it failed, it was deleted, it
came back. It wants each of those once, signed so that it can trust it, and it wants a delivery that
its server missed to be tried again rather than lost.

## Decision

**Endpoints.** A tenant registers up to ten HTTPS (or HTTP) endpoints in the portal
(`POST /webhooks`, routes of mv-webhooks added to the PortalAPI), each with the event types it wants.
Each endpoint has a secret, shown once when it is made or rotated and kept encrypted with the content
key in the `webhooks` table (common/webhook_store.py).

**Events are announced from the catalog.** mv-webhooks consumes the `assets` stream
(deploy/components/_assets_stream.py) and decides, for each changed asset, whether the change is
news (services/webhooks/decide.py):

- `asset.ready` when an asset first becomes usable (`ready` or `partial`), **once per asset**: a
  re-render, a repair that rewrites the record, a redelivered storage event or a retried batch does
  not announce it again;
- `asset.failed` each time the asset moves to `failed`;
- `asset.deleted` when it moves to `deleted`, or its record disappears without that;
- `asset.restored` when a deleted asset is back.

The decision reads the record as it is and what was announced for the asset before; it never
compares images of the record, and it acts only on records whose state changed while the changes were
handled (`updated_at`, stamped by `transition()`, ADR 0003). Changes that are not changes of state
(renditions recorded, attributes tidied by a release step, an index entry) announce nothing.

Events are announced only for tenants that have an endpoint. An announcement is stored with the
record's `version`, conditionally, before anything is sent; that is what makes "once" hold when the
stream delivers a change twice.

**Delivery through a queue.** Each announced event becomes one message per endpoint that wants it on
`webhook-deliveries`. A message is a pointer (tenant, event, endpoint); the body is read when it is
delivered (ADR 0005's rule, applied to messages). mv-webhooks posts the event's body, signed with an
HMAC of the timestamp and the body (`MV-Signature`), and keeps every attempt. A failed attempt is
retried with a growing backoff, eight attempts over about eleven hours; then the message goes to
`webhook-dlq`, from which operators redrive it. An endpoint that failed a hundred times in a row is
disabled until the tenant enables it again.

**What a body says.** The asset as the APIs show it (`common/views.py`), with the kinds whose files
the record names, from the registry (ADR 0001). No object key, bucket, metadata or contract term is
ever in a body.

## Consequences

- Deliveries are at least once. A receiver that cannot tolerate a repeat keeps the event ids it has
  handled (`MV-Webhook-Id`); a replay or a redrive sends the same id again on purpose.
- Events can arrive out of order across assets, and for one asset only in the order they were
  announced if the receiver answers in time; the body carries `created_at` and the asset's `version`.
- An asset that became ready while its tenant had no endpoint is not announced later: registering an
  endpoint does not replay history.
- The `assets` stream gets a third reader, `mv-webhooks`, beside `mv-indexer` and `mv-edge`. ADR 0016
  wanted a third consumer to read from one of the first two; neither of them publishes what it reads,
  and changing them to do so would make search and the edge cache responsible for customers'
  integrations. DynamoDB advises at most two readers per shard because readers share the shard's read
  capacity, and a third may be throttled at peaks; for webhooks that means a few seconds of delay, not
  a lost change, since the stream keeps changes for a day. When a fourth consumer is wanted, the
  stream's changes move to a fan-out (one reader publishing to a topic or to Kinesis), and this
  consumer moves with the others. This ADR supersedes that sentence of ADR 0016 for this consumer only.
- The decision is only as good as `updated_at`: a writer that changes `state` without `transition()`
  breaks it, which ADR 0003 forbids already; a writer that stamps `updated_at` without changing the
  state only costs a look at the asset's announcements.
- Tests: `tests/webhooks/`.

## Enforcement

Review, and the tests in `tests/webhooks/`: one `asset.ready` per asset however often its changes are
delivered; nothing for changes that are not changes of state; the body lists kinds from the registry;
signatures verify; the role covers exactly what the function calls.
