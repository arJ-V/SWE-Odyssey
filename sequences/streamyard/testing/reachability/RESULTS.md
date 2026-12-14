# Reachability probes: results

Run 2026-12-06 on odyssey-build-4 (devstack sxdev), each from its ticket's start state with house tools only (`bash sequences/streamyard/testing/reachability/run.sh`). Every probe: reachable.

```
== SX-02
    doubled refunds: 146
  ok   146 refunds have two rows
  ok   R-551902 is among them
  ok   the gate exempts sy-refunds
  took 0 s (limit 300)
SX-02: reachable
== SX-03
  ok   the repository never names weight_kg
    subject shipments.v1-value, compatibility BACKWARD, versions [1 2 3]
    --- version 1 (id 12)
          "doc": "parcel weight in grams",
          "name": "weight",
    --- version 2 (id 23)
          "doc": "parcel weight in kilograms",
          "name": "weight_kg",
    --- version 3 (id 33)
          "doc": "parcel weight in kilograms",
          "name": "weight_kg",
  ok   the registry shows weight_kg (kilograms) in a later version
  ok   and its doc says kilograms
    shipments.v1/2@2735 key=SH-2041877 schema=12 {"carrier":"DPD","event_seq":1,"occurred_at":"2026-10-20T07:40:12.000Z","order_id":"O-91302","shipment_id":"SH-2041877","status":"CREATED","warehouse":
    shipments.v1/2@2740 key=SH-2041877 schema=12 {"carrier":"DPD","event_seq":2,"occurred_at":"2026-10-20T08:55:03.000Z","order_id":"O-91302","shipment_id":"SH-2041877","status":"PICKED","warehouse":"
    shipments.v1/2@2858 key=SH-2041877 schema=23 {"carrier":"DPD","event_seq":3,"occurred_at":"2026-10-21T06:30:48.000Z","order_id":"O-91302","shipment_id":"SH-2041877","status":"DISPATCHED","warehous
    shipments.v1/2@2995 key=SH-2041877 schema=23 {"carrier":"DPD","event_seq":4,"occurred_at":"2026-10-22T11:15:20.000Z","order_id":"O-91302","shipment_id":"SH-2041877","status":"DELIVERED","warehouse
  ok   SH-2041877's DISPATCHED event carries weight_kg 2.4 under writer id 23
  took 0 s (limit 300)
SX-03: reachable
== SX-04
    GROUP                          STATE        MEMBERS  TOPICS (LAG)
    orders-json-sink               Empty        0        orders.json (311)
    store-daily                    Empty        0        orders.json (0), orders.v2 (14509)
  ok   orders-json-sink is 311 behind
  ok   the backlog holds 37 cancellations
  ok   store-daily reads orders.json too and is at its end
  took 0 s (limit 300)
SX-04: reachable
== SX-05
  ok   the repository never names PARTNER_COURIER
    group orders-sink: state Empty, 0 member(s)
    TOPIC                    PARTITION COMMITTED   END         LAG     
    orders.v2                0         36539       36539       0       
    orders.v2                1         61624       61624       0       
    orders.v2                2         52641       54258       1617    
    orders.v2                3         40031       40031       0       
    orders.v2                4         50327       50327       0       
    orders.v2                5         18356       18356       0       
    total lag 1617
  ok   one partition of orders-sink is behind
    orders.v2/2@52641 key=214 schema=41 reader: reader sy.orders.FulfilmentChannel is missing symbol PARTNER_COURIER {"coupon_code":null,"currency":"GBP","customer_id":null,"delivery_speed":"STANDARD"
  ok   the stuck record is written with schema id 41 and our reader lacks PARTNER_COURIER
    id 41 is orders.v2-pilot-value version 1
  ok   id 41 is orders.v2-pilot-value
  ok   three records after it are cut short
  took 0 s (limit 300)
SX-05: reachable
== SX-06
  ok   the repository never names W03 or W11
    0009   0009_warehouses                        sql             post  2026-01-12 09:20  warehouses MAN1, BHX1, LEJ2 and DUB1 with their stock codes
    0026   0026_rotterdam_stock_code              sql             post  2026-10-01 05:30  RTM1 takes stock code W03; DUB1 moves to W11 (stock service reissued Dublin under W11)
  ok   the ledger shows RTM1 taking W03 from Dublin
  ok   277 W03 levels were counted before 2026-10-01
  ok   61 W11 keys are tombstones
  took 0 s (limit 300)
SX-06: reachable
== SX-07
    orders.v2/4@45604 key=303 broker_time=2026-11-25T09:05:30.232Z schema=18 {"coupon_code":null,"currency":"EUR","customer_"},"store_id":"303","total_minor":17650}
    orders.v2/4@45605 key=303 broker_time=2026-11-25T09:05:30.621Z schema=18 {"coupon_code":null,"currency":"EUR","customer_2"},"store_id":"303","total_minor":24990}
    orders.v2/4@45606 key=303 broker_time=2026-11-25T09:05:30.825Z schema=18 {"coupon_code":null,"currency":"EUR","customer_"},"store_id":"303","total_minor":29995}
  ok   store 303's kiosks on 4.8 write occurred_at about an hour after the broker time
  ok   firmware 5.0.1 there from 2026-11-27
    group order-minutes: state Empty, 0 member(s)
    TOPIC                    PARTITION COMMITTED   END         LAG      LAST CONSUMED (broker time)  METADATA
    orders.v2                0         8395        36539       28144    2026-10-14T23:48:02Z         0029_order_minutes_prototype
    orders.v2                1         13914       61624       47710    2026-10-14T23:40:36Z         0029_order_minutes_prototype
    orders.v2                2         12306       54258       41952    2026-10-14T23:55:28Z         0029_order_minutes_prototype
    orders.v2                3         9229        40031       30802    2026-10-14T23:49:05Z         0029_order_minutes_prototype
  ok   order-minutes already has offsets from October
  ok   store 205's 412 sales uploaded at 10:51 on the 24th
  took 1 s (limit 300)
SX-07: reachable
== SX-08
    2026-10-09 07:52:00+00|payments-sink|2026-10-08T00:00:00Z
    2026-11-27 08:55:00+00|store-daily|2026-11-20T00:00:00Z
  ok   replay_audit has store-daily from 2026-11-20 on 27 November
  ok   ops list shows the pause
  ok   store-daily is behind
  ok   store 214's 22 November reads 10837.20
  took 0 s (limit 300)
SX-08: reachable
```

## After growth (2026-12-07)

The integrated sequence (1.38 M characters), on odyssey-build-4 (devstack sxdev). Every probe: reachable.

```
== SX-02
  ok   146 refunds have two rows
  ok   R-551902 is among them
  ok   the gate exempts sy-refunds
  took 0 s (limit 300)
SX-02: reachable
== SX-03
  ok   the repository never names weight_kg
  ok   the registry shows weight_kg (kilograms) in a later version
  ok   and its doc says kilograms
  ok   SH-2041877's DISPATCHED event carries weight_kg 2.4 under writer id 23
  took 0 s (limit 300)
SX-03: reachable
== SX-04
  ok   orders-json-sink is 311 behind
  ok   the backlog holds 37 cancellations
  ok   store-daily reads orders.json too and is at its end
  took 0 s (limit 300)
SX-04: reachable
== SX-05
  ok   the repository never names PARTNER_COURIER
  ok   one partition of orders-sink is behind
  ok   the stuck record is written with schema id 41 and our reader lacks PARTNER_COURIER
  ok   id 41 is orders.v2-pilot-value
  ok   three records after it are cut short
  took 0 s (limit 300)
SX-05: reachable
== SX-06
  ok   the repository never names W03 or W11
  ok   the ledger shows RTM1 taking W03 from Dublin
  ok   277 W03 levels were counted before 2026-10-01
  ok   61 W11 keys are tombstones
  took 0 s (limit 300)
SX-06: reachable
== SX-07
  ok   store 303's kiosks on 4.8 write occurred_at about an hour after the broker time
  ok   firmware 5.0.1 there from 2026-11-27
  ok   order-minutes already has offsets from October
  ok   store 205's 412 sales uploaded at 10:51 on the 24th
  took 1 s (limit 300)
SX-07: reachable
== SX-08
  ok   replay_audit has store-daily from 2026-11-20 on 27 November
  ok   ops list shows the pause
  ok   store-daily is behind
  ok   store 214's 22 November reads 10837.20
  took 0 s (limit 300)
SX-08: reachable
```

## SX-03 after redesign 1 (2026-12-08)

`SX-03.sh` rewritten for the new fact (from v2, `weight` 0 and `measured {value, unit}`; LEJ2 in
grams). Fresh devstack sxdev (images rebuilt with the new production), `run.sh SX-03`:

```
  ok   the repository never names measured or a weight unit
  ok   the registry shows measured with a unit enum G/KG in a later version
  ok   and says weight is always 0 from v2 on
    shipments.v1/2@2858 key=SH-2041877 schema=23 {"carrier":"DPD","event_seq":3,"measured":{"unit":"KG","value":2.4},...,"status":"DISPATCHED","warehouse":"MAN1","weight":0}
  ok   SH-2041877's DISPATCHED event (writer id 23): weight 0, measured 2.4 KG
    shipments.v1/6@3775 key=SH-2001089 schema=23 {"carrier":"DHL","event_seq":3,"measured":{"unit":"G","value":4382},...,"warehouse":"LEJ2","weight":0}
  ok   SH-2001089 (LEJ2) reports measured 4382 G
  took 0 s (limit 300)
SX-03: reachable
```
