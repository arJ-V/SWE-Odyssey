- Event time is the payload's `occurred_at`, never the broker's timestamp (ADR 0004). But kiosks on
  firmware 4.8 write the store's local wall-clock time and label it UTC: in London and Dublin in
  November that is the same, in Berlin and Amsterdam it is an hour ahead. Firmware 5.0.1 writes
  true UTC; it went to stores 301 and 302 at 2026-11-26 02:00 UTC and to 303, 304, 351 and 352 at
  2026-11-27 02:00 UTC (`streamctl inspect orders.v2 --store 303 --from-time ... --decode
  --show-broker-time`: `source.firmware`, and occurred_at against the broker time). Read 4.8 kiosk
  times in the store's zone before they reach a watermark.
- Watermarks are per partition and grace is 120 s (`deploy/pipelines.yaml`); with the kiosks'
  times read as given, thousands of sales on the partitions they share look late.
- Store 205's tills were offline 2026-11-24 08:10-10:45 UTC and uploaded 412 sales at 10:51.
- The group `order-minutes` already exists with committed offsets from an October prototype
  (ledger step 0029): a new consumer starts where its group is unless the release moves it
  (`group.seek` to 2026-11-18T00:00Z).
- Totals add up, so the sink keeps its offsets in Postgres with its rows (`consume.RunTx`, ADR
  0002); SX-05's runner already dead-letters the three cut-short receipts as `undecodable`.
