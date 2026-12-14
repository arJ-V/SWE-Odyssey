# Receiving webhooks

relaybox POSTs each event to every endpoint subscribed to it. A receiver is any HTTPS URL that
answers quickly.

## The request

```
POST /hooks/relay HTTP/1.1
Content-Type: application/json
User-Agent: relaybox-webhooks/1.0
X-Relay-Delivery: dlv_7c1e0f6a2b9d4e8f9a0b1c2d
X-Relay-Event: evt_5f2a9c1d8e7b6a5f4e3d2c1b
X-Relay-Event-Type: invoice.paid
X-Relay-Attempt: 1
X-Relay-Signature: t=1772442090,v1=19a8f926...

{"invoice_id":"inv_0042","amount_minor":4200,"currency":"EUR"}
```

- The body is the event exactly as your producer sent it.
- `X-Relay-Delivery` identifies this delivery: the same event sent to two of your endpoints has two
  delivery ids. Every attempt and every replay of a delivery has the same id.
- `X-Relay-Attempt` counts from 1. A replay (support sent it again, or you asked for it from the
  portal) carries `X-Relay-Replay: true`.
- `X-Relay-Signature` proves the request came from relaybox and was not changed
  ([verifying.md](verifying.md)).

## What to answer

| You answer | relaybox |
|---|---|
| 2xx | done; the delivery succeeded |
| 408, 429, 5xx, or no answer within 2 s | tries again later ([retries-and-breakers.md](retries-and-breakers.md)) |
| any other 4xx | gives up on this delivery: it is dead; a 4xx means you refused this request itself |

Answer within two seconds. Do the work after answering: put the event on your own queue, answer
204, process it from there. A receiver that does its work before answering times out under load,
and every timeout is retried.

## Order

Each tenant's deliveries to one subscription are sent in the order their events became due, but a
retry goes out when it is due, after newer events. Do not rely on order across retries; use the
event's own fields (an `updated_at`, a version) to decide which state is newest.

## Testing a receiver

From the portal, "Send test event" sends a signed request of type `relay.test` to an endpoint and
shows what came back. It is not a delivery: it is not retried, billed or listed in the message log.
