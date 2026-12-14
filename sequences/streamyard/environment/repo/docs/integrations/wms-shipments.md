# Warehouse shipments (WMS): integration kickoff

From the WMS team's kickoff with us, September 2026. The WMS team owns the topic and its schema;
this note records what they told us at the start, so we can plan the consumer.

## The topic

- **`shipments.v1`**, created and owned by the WMS team. Eight partitions, keyed by
  `shipment_id`, retention off (the full history is kept).
- Subject **`shipments.v1-value`** in the shared registry, compatibility set by the WMS team.
- One event per status change of a shipment. A shipment is one parcel out of one warehouse for
  one marketplace order.

## The event (v1)

| Field | Type | Notes |
|---|---|---|
| `shipment_id` | string | `SH-` and seven digits |
| `order_id` | string | the marketplace order (our `orders.order_id`) |
| `warehouse` | string | the warehouse id, as in our `warehouses` table (MAN1, BHX1, ...) |
| `status` | enum `CREATED`, `PICKED`, `DISPATCHED`, `DELIVERED` | |
| `carrier` | string | the carrier's name |
| `weight` | int | parcel weight in grams |
| `event_seq` | int | 1-based sequence of the shipment's events |
| `occurred_at` | timestamp-millis | when the status changed, UTC |

## What they asked of consumers

- Events of one shipment arrive in `event_seq` order on one partition, but the WMS may send an
  event again (after a failover or a fix on their side); a consumer must not take a repeated
  event for a new one.
- They start producing on 1 October 2026 and expect to extend the event later in the autumn.

## Our plan

A consumer `sy-shipments` in group `shipments-sink` landing one row per shipment, for customer
service's parcel view. Not started yet.
