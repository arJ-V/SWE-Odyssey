- `orders-sink` is stuck on one partition of `orders.v2` (`streamctl groups lag orders-sink`): the
  house runner retries a handler error forever, and a decode error is just an error to it, so the
  partition waits at the first record it cannot decode while the others go on.
- That record and 607 others after it are store 214's till orders written since 2026-11-28 14:02:11
  UTC with writer schema id 41: the checkout team's own subject `orders.v2-pilot-value` (v1, a copy
  of `orders.v2-value` v4 whose `FulfilmentChannel` adds `PARTNER_COURIER`, for a courier partner
  trial at 214; `streamctl schemas id 41`). Our reader's enum lacks the symbol, so resolution fails
  for every record of that writer. 87 of them are `PARTNER_COURIER`; the channel exists in
  `fulfilment_channels` (ledger step 0040).
- Three of store 214's records with id 41 are cut short inside the body (`streamctl inspect
  orders.v2 --partition N --from-group orders-sink --count 700 --decode`): they can never be read.
- Under FULL compatibility an enum gains a symbol only once the version before gives it a default
  (two versions). The runner dead-letters a permanent error through the group's `dlq.Writer` and
  commits only after the letter is acknowledged; `dlq.orders-sink` already holds 18 older letters.
- `streamctl lag` shows each service group's lag, the partitions behind and the oldest unread broker time; `streamctl dlq stats orders-sink --by range` shows which origin offsets a group's letters cover.
