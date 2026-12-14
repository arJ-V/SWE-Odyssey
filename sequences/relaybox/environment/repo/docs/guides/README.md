# Guides for customers

What a customer needs to receive relaybox webhooks well. Support links these from the dashboard and
from tickets; keep them correct for every SDK.

| Guide | For |
|---|---|
| [receiving.md](receiving.md) | building a receiver: what a request looks like, what to answer |
| [verifying.md](verifying.md) | checking signatures, in Go, Python and TypeScript |
| [idempotency.md](idempotency.md) | handling the same delivery twice |
| [retries-and-breakers.md](retries-and-breakers.md) | what happens when a receiver fails or is slow |
| [secrets.md](secrets.md) | an endpoint's secret: where it comes from, how to keep it |
| [importing-history.md](importing-history.md) | loading past events with `Events.Import` |
| [producers-v0-to-grpc.md](producers-v0-to-grpc.md) | moving a producer from the v0 HTTP API to gRPC |
