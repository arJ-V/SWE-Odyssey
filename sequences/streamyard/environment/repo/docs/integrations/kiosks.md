# Kiosks

Self-service kiosks take orders in the stores that have them (`store_devices`, device type
KIOSK). Each kiosk is `K<store>-NN`.

## How their orders reach us

The kiosks send each order as a JSON message on **`orders.json`** (three partitions, keyed by
store id), which `sy-kiosk-json` (group `orders-json-sink`) lands in `orders` with source
`kiosk-json`, and which `sy-daily` counts in the store's daily totals.

```json
{"type": "placed", "order_id": "O-123456", "store": "901", "kiosk": "K901-01",
 "at": "2025-06-02 18:04:12", "currency": "GBP",
 "items": [{"sku": "SKU-10293", "qty": 2, "price": "3.49"}], "total": "6.98"}
{"type": "cancelled", "order_id": "O-123456", "store": "901", "kiosk": "K901-01",
 "at": "2025-06-02 18:20:01", "currency": "GBP", "total": "6.98"}
```

- `at` has no zone: see `internal/kiosk/localtime.go`.
- Prices and totals are decimal strings in the store's currency (ADR 0007).
- A cancellation comes from the kiosk when a customer abandons a paid order at the counter; it
  repeats the order's total.

Messages the kiosk sink cannot land go to `dlq.orders-json-sink`.
