# 5. Content events

Status: accepted

## Decision

- Everything downstream of the content service learns about content through messages on the SNS
  topic `content-events`. A message body is one JSON event; `contracts/events/<Event>.schema.json`
  is its contract. The content service validates every event against its contract before
  publishing, and contracts are closed (`additionalProperties: false`): a field that is not in
  the contract does not leave the building.
- Every message carries the attributes in `contracts/events/attributes.yaml`: `event`, `section`
  and `tags`. `tags` is a string array, one element per tag, so that a subscription can ask for
  "articles tagged X" with a filter policy.
- `contracts/events/subscriptions.yaml` lists who listens: one queue per consumer, whether the
  queue gets the bare event (`raw: true`) or the SNS envelope, and the subscription's filter
  policy. The `events` component creates exactly what the file says. Each queue has a dead-letter
  queue; a message that keeps failing ends up there instead of blocking the queue.
- A consumer that cannot process a message raises. It never swallows the failure: a message that
  is acknowledged is gone.

## Consequences

`deskctl verify` checks that every event the code names has a contract, that contracts are closed
and carry the envelope fields, and that subscriptions filter only on declared attributes and
known events.
