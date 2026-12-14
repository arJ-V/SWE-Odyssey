# The stock service: integration notes

The stock service (owned by the inventory team) publishes the stock level of every SKU at every
warehouse. We do not consume it yet; this is what we know of it.

## The topic

- **`inventory.state`**, owned by the stock service. Twelve partitions, **compacted**
  (`cleanup.policy=compact`): the latest record per key is the current level.
- **Key:** `<stock code>:<sku>`, for example `W02:SKU-10293`.
- **Value:** `StockLevel` (subject `inventory.state-value`): `sku`, `stock_code`, `on_hand`,
  `as_of` (when the level was counted), and later fields the owners add.
- **Withdrawal:** a null value (a tombstone) under a key means the SKU was withdrawn from that
  warehouse. The topic retains tombstones.
- A level is republished whenever it changes; a SKU that does not move keeps its last level, so
  `as_of` can be weeks old for a slow-moving line.

## Warehouses and stock codes

The stock service identifies warehouses by its own stock codes. Our mapping from warehouse id to
stock code is `warehouses.stock_code` (`streamctl warehouses list`, `pkg/stores`).
