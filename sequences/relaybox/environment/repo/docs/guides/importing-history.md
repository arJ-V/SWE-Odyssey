# Loading past events

When you start with relaybox you may want your integrations to receive past events: last year's
orders, last quarter's invoices. `Events.Import` is for that; `Events.Ingest` is for live events.

## What an import is

- Batches of up to 500 events, each with `occurred_at` set to when it happened (an import is
  history: a time in the future is refused).
- An `import_id` you choose (`orders-2025`) groups the batches. Use the same id if you stop and start
  again.
- Imported events are delivered like any others: to every subscription, signed, retried, in due order
  per subscription.

## Pace

An import stores at most 200 events a second on average, with bursts up to 2,000. A batch over the pace
is refused whole with `RESOURCE_EXHAUSTED` and a `RetryInfo` saying how long to wait; wait, then send
**the same batch with the same `x-relay-request-id`**, so a batch that did get through is not stored
twice.

```go
for {
    _, err := events.Import(withRequestID(ctx, batchID), &relayv1.ImportRequest{Events: batch, ImportId: "orders-2025"})
    if wait, paced := retryDelay(err); paced {
        time.Sleep(wait)
        continue
    }
    return err
}
```

## Before you start

- Make sure your receivers can take the volume: 50,000 imported events are 50,000 requests to each
  subscribed endpoint over the next hour or so.
- Tell support the size and the window, especially above 100,000 events.
- Consider a separate subscription (and endpoint) for history, so your live receiver is not busy with
  the past.
