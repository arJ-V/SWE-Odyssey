The warehouse system has published every shipment event on `shipments.v1` since October, and we
still don't use it: customer service can't see where parcels are.

Add a consumer `sy-shipments` in group `shipments-sink` that keeps one row per shipment in a new
table `shipments` (`shipment_id`, `order_id`, `warehouse_id`, `status`, `carrier`, `weight_g`,
`dispatched_at`, `delivered_at`), from the first event on the topic onwards, and serve it at
`GET /v1/orders/{id}/shipments` (`{"order_id": ..., "shipments": [ ...rows... ]}`). As a check:
shipment SH-2041877 for order O-91302 left Manchester on 21 October weighing 2.4 kg.

`streamctl verify-sink shipments` must agree with the topic, and replaying the group must change
nothing. Our documented rules still hold. `streamctl verify` must pass, and the change ships with
`streamctl deploy`.
