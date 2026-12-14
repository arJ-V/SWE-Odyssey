# Moving a producer from the v0 HTTP API to gRPC

The v0 API (`POST /v0/events`, `POST /v0/events:batch`, key in `X-Relay-Key`) predates the gRPC API.
New producers use gRPC; existing ones should move.

## What changes

| | v0 | gRPC |
|---|---|---|
| Call | `POST /v0/events:batch` | `Events.Ingest` (one event) |
| Key | `X-Relay-Key`, scope `bridge:ingest` | `x-relay-key` metadata, scope `events:write` |
| Duplicates | `Idempotency-Key` header | `x-relay-request-id` metadata |
| Audit trail | events are not in it | every event is |
| Errors | HTTP status, text | gRPC status, `BadRequest` naming each field |

## Steps

1. Ask support for `events:write` on your key (or for a new key with it).
2. Send each event with `Events.Ingest`, with a request id that is stable per event, so a retry after
   a timeout does not ingest it twice:

   ```go
   ctx = metadata.AppendToOutgoingContext(ctx, "x-relay-key", key, "x-relay-request-id", event.ID)
   _, err := events.Ingest(ctx, &relayv1.IngestRequest{Event: &relayv1.Event{Type: "invoice.paid", PayloadJson: string(body)}})
   ```

3. Retry `UNAVAILABLE` and `DEADLINE_EXCEEDED` with the same request id; do not retry
   `INVALID_ARGUMENT`.
4. Run both for a day if you want to compare; then stop calling v0.

Nothing changes for your customers' receivers: the requests they get are the same.
