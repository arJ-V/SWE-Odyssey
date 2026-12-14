# sy-kiosk-json

Lands the kiosks' JSON orders from `orders.json` in `orders`, with `source` `kiosk-json`. The
message format, and what the kiosks send, is docs/integrations/kiosks.md.

| | |
|---|---|
| Group | `orders-json-sink` |
| Reads | `orders.json`, three partitions keyed by store |
| Writes | `orders`, `order_lines` |
| Dead letters | `dlq.orders-json-sink` |
| Code | `cmd/sy-kiosk-json/main.go`, `internal/kiosk/` (the message), `internal/orders/kiosk.go` (landing it) |

## How it differs from the other consumers

It predates the runner and runs its own poll loop on a franz-go client, with the client's
periodic commit (`tools/gate/allowlist.yaml` has its exemption from `H2-commit-path`, and the
reason). Each message is landed in its own transaction. A message that cannot be parsed, names a
store the directory does not have, or breaks a rule of the kiosk format is sent to its dead
letters with reason `invalid`; a database error is tried a few times, and then the process exits
with it (ADR 0017) and, started again, goes on from its last commit. A cancellation marks the
order cancelled, as for `orders.v2`.

It has no verify-sink spec; `GET /v1/orders/{id}` shows a kiosk order like any other, with its
`source`.

## Operating it

- Its position: `bin/streamctl lag orders-json-sink`.
- `bin/streamctl inspect orders.json --partition P --offset O --count 1` shows a message as the
  kiosk sent it (JSON, no schema).
- `streamctl status` shows it as paused when a ledger step paused it (ADR 0005).

The allowlist's reason gives its future: it is retired when the kiosks have moved to `orders.v2`
(topic-retirement.md for how a path is retired).
