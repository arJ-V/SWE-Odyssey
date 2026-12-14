# Handling the same delivery twice

relaybox delivers at least once. The same delivery can reach you more than once:

- your receiver processed a request but its answer was lost (a timeout, a dropped connection), so
  relaybox tried again;
- a dispatcher stopped while your request was in flight, and the delivery was sent again by another
  after its lease ran out;
- support or you replayed it.

All of these carry the same `X-Relay-Delivery`.

## Make your receiver idempotent

Record each delivery id you have processed, in the same transaction as the work it caused, and skip
a delivery you have seen:

```sql
INSERT INTO processed_webhooks (delivery_id, received_at) VALUES ($1, now())
ON CONFLICT (delivery_id) DO NOTHING
RETURNING delivery_id;          -- no row back: already processed, answer 2xx and stop
```

Keep ids for at least the longest retry schedule you are on (a day on `standard`, two weeks on
`patient`) plus however long you might replay.

A replay is a new request for the same delivery: if you want it processed again (that is why support
replayed it), check `X-Relay-Replay: true` and decide in your code.

## The event, not the delivery

If the same event reaches two of your endpoints, those are two deliveries with two ids. To act on
each event once across endpoints, record `X-Relay-Event` instead.
