# Example receivers

Minimal receivers that verify relaybox's signatures and answer at once, doing the work after. Each
reads its secret from `RELAY_WEBHOOK_SECRET` and records delivery ids to skip repeats
(docs/guides/idempotency.md).

| Example | Run |
|---|---|
| `go-receiver/` | `go run ./sdk/examples/go-receiver` |
| `python-receiver/` | `python3 sdk/examples/python-receiver/receiver.py` (standard library only) |
| `ts-receiver/` | `node --experimental-strip-types sdk/examples/ts-receiver/receiver.ts` |

Point an endpoint at one with the development receiver's URL replaced (`http://127.0.0.1:8085/hooks`)
and send a test event from the portal.
