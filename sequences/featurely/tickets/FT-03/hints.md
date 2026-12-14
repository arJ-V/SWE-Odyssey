- The board's numbers come from the streaming version's handler: it maps each landed event to counter
  increments (zone, UTC day, input, delta) through the handler API, and skips test accounts.
- A cancellation is a separate `order_cancelled` event repeating the order's `order_id`, `zone_id`,
  `customer_id` and the time it was placed (`order_time_ms`). A standing order is one placed and not
  cancelled, so a cancellation counts against the day its order was placed.
- A published version's handler is part of its locked definition: once it changes,
  `bin/featctl validate` fails (H2-published) and deploy refuses the version until it is amended with
  `bin/featctl publish zone_orders_today@1 --amend "<reason>"`. The lock's history is append-only.
- After the amendment, `bin/featctl deploy --component stream` rebuilds that version's stored counters
  from the landing area.
- A rebuild (and so deploy's rebuild of an amended version) replays the landing area through
  `featurely.landing.replay`, which only drops a redelivery that directly follows its first delivery.
  The orders producer redelivered its last two batches this morning after another batch had landed,
  so a rebuild counts them twice; each batch id must count once, wherever its redelivery lands.
- Fixing the handler and the replay is not enough on production's data: at 05:41Z on 2 March the order
  service delivered a new batch, `orders-20260302-0541`, that repeats order events (placed and
  cancelled) of three areas' zones between 01:00Z and 05:00Z under new event ids. Some of those orders
  were cancelled after 05:00Z, in the batch that landed before the re-send, so the re-sent placement
  comes after its cancellation. An order event's identity is its `type` and `order_id`, not its
  `event_id`: the board must count each once, live (the consumer, per UTC day of the event's own time,
  so a re-send landing after midnight is still recognised), in a rebuild, and in offline ingest
  (against `raw.events`, never the online store). `bin/featctl landing show orders-20260302-0541` and
  `bin/featctl query` of 2 March's orders for z_castle_02 show it.
- The board (`consumers/ops_board`) is a small service now; `bin/featctl run ops_board --json` prints
  the zone counts the graders read, and `run ops_board board` / `run ops_board zone z_castle_02` are its
  richer views of the same SDK values. The zone directory (`consumers/ops_board/zones.yaml`) lists every
  zone; the board must keep rendering all of them.
- The streaming counters' slot does not move in this fix, so the Go and TypeScript direct readers
  (`clients/`, ADR 0013) need no change; the gate's H3-vectors holds them to keys.py.
