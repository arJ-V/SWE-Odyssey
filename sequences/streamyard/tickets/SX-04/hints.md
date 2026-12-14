- `orders-json-sink` has been paused since 2026-11-17 17:40 UTC (ledger step 0037, `streamctl
  status`) with 311 messages it never consumed: 274 placements and 37 cancellations of orders
  placed earlier that day (`streamctl groups list --topic orders.json`, `streamctl inspect orders.json
  --from-group orders-json-sink --decode`). They must land before the topic goes, and the release
  is the only thing that runs between the old and the new state: an ops step (`go`, a registered
  operation in `internal/ops`) can run the old landing logic once, then `group.delete` and
  `topic.delete` steps retire the group and the topic, in that order. A cancellation must change
  the order.
- `store-daily` (sy-daily) reads `orders.json` as well as `orders.v2`; `pkg/codec`'s orders decoder
  falls back to kiosk JSON for values without the Avro header.
- A retired topic is listed under `retired:` in `topics/topics.yaml`, and nothing outside
  `internal/ops` may refer to it. A retired dead-letter topic stays in `deploy/dlq.yaml` with
  `retired: true`.
- The kiosks' JSON times are store-local (`internal/kiosk/localtime.go`).
