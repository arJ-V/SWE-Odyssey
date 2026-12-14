# API reference

The relay API is gRPC, package `relay.v1` (`api/relay/v1`), served by `relay-api` on
`RELAY_API_ADDR` (127.0.0.1:7400). Every call sends its key in `x-relay-key`; idempotent calls also send
`x-relay-request-id` (ADR 0005). This reference is written from the protos and `api/rpc_registry.yaml`;
the protos are the source of truth. The customer portal's HTTP API is [portal.md](portal.md).

| Service | Calls | Reference |
|---|---|---|
| `Admin` | 12 | [admin.md](admin.md) |
| `AuditExport` | 4 | [audit-export.md](audit-export.md) |
| `Console` | 15 | [console.md](console.md) |
| `Endpoints` | 4 | [endpoints.md](endpoints.md) |
| `Events` | 2 | [events.md](events.md) |
| `Meter` | 2 | [meter.md](meter.md) |
| `Subscriptions` | 5 | [subscriptions.md](subscriptions.md) |
| portal (HTTP/JSON) | 23 routes | [portal.md](portal.md) |

Errors and request ids: [errors.md](errors.md).
