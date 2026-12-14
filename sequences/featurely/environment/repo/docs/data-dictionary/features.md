# Features

Every version in `registry/features/`, field by field. What a feature *means* to a model owner is
`docs/features/catalog.md`; this page adds what a reader needs to handle the value: its type and
unit, where it comes from, how it is served and who reads it. `bin/featctl registry list` and
`bin/featctl registry consumers` are always current; this page is as of its last edit.

Columns of the tables below:

- **dtype / unit**: the registry's dtype and what one unit is. `money` and averages of money are
  minor units.
- **window**: what the value looks back over, ending at the run's cutoff (batch) or now (streaming).
- **policy**: what a missing value becomes (ADR 0004).
- **ttl / lag**: a batch run is served from its cutoff + lag, and never at or after its cutoff + ttl
  (ADR 0002). Configuration, from the registry entry.
- **published**: the lock's `published_at`.

## customer_core (entity `customer`, one hash per profile)

### `customer_avg_basket_30d@1`

| | |
|---|---|
| Owner | risk-analytics |
| Status | published 2025-07-14, online |
| dtype / unit | float64, minor units (an average of amounts) |
| Window | 30 days, `[$as_of - 30 days, $as_of)` on event time |
| Definition | `avg(amount_minor)` of the profile's `order_placed` events in the window (`features/customer_avg_basket_30d/v1.sql`). Every order placed counts, as it was ordered |
| Policy | `constant`, `fill_value` 4150.0 (the median basket when the version was published) |
| ttl / lag | 48h / 30m |
| Sources | orders (`amount_minor`, `type`, `time_ms`) |
| As a model input | `avg_basket_usd` (transform `dollars`) in the export, the basket propensity spec and the refund watch spec |

### `customer_days_since_last_order@2`

| | |
|---|---|
| Owner | growth-ml |
| Status | published 2025-10-06, online |
| dtype / unit | int, whole days of 24 hours |
| Window | all history before the cutoff |
| Definition | `floor((as_of - max(event_time)) / 24 h)` over the profile's `order_placed` events before the cutoff (`features/customer_days_since_last_order/v2.sql`) |
| Policy | `constant`, `fill_value` 365 (never ordered) |
| ttl / lag | 48h / 3h |
| Sources | orders (`type`, `time_ms`) |
| As a model input | `days_since_last_order`, capped at 180 (`cap_180` in the export, `cap:180` in the specs) |

### `customer_days_since_last_order@1` (deprecated, offline only)

| | |
|---|---|
| Status | published 2025-03-03, deprecated; `online: false`, so it has runs but no slot |
| dtype / unit | int, calendar days |
| Definition | The difference between the date of the profile's last order event (placed or cancelled) and the cutoff's date. An order at 23:50Z was a day old ten minutes later. Superseded by version 2 ([postmortem 2025-09-22](../postmortems/2025-09-22-days-since-last-order.md)) |
| Policy | `null` |
| Why it is kept | Training sets built with it can be rebuilt; it is not served and nothing new may read it |

### `customer_sessions_30d@1`

| | |
|---|---|
| Owner | growth-ml |
| Status | published 2025-03-03, online |
| dtype / unit | int, sessions |
| Window | 30 days |
| Definition | `count(*)` of the profile's `session_started` events in the window, any platform |
| Policy | `zero` |
| ttl / lag | 48h / 30m |
| Sources | sessions (`time_ms`) |
| As a model input | `sessions_30d` (no transform) |

### `customer_support_tickets_90d@1`

| | |
|---|---|
| Owner | growth-ml |
| Status | published 2025-05-19, online |
| dtype / unit | int, tickets |
| Window | 90 days |
| Definition | `count(*)` of the profile's `ticket_opened` events in the window, any topic |
| Policy | `zero` |
| ttl / lag | 48h / 30m |
| Sources | support (`time_ms`) |
| As a model input | `has_support_ticket_90d` (transform `flag`: 1 when above 0) |

## customer_refunds (entity `customer`)

Refund behaviour, read by Risk (`registry/views.yaml`).

### `customer_refunds_90d@1`

| | |
|---|---|
| Owner | risk-analytics |
| Status | published 2025-07-14, online |
| dtype / unit | int, refunds |
| Window | 90 days |
| Definition | `count(*)` of the profile's `refund_issued` events in the window; a partial refund is one refund, every reason counts |
| Policy | `zero` |
| ttl / lag | 48h / 30m |
| Sources | refunds (`time_ms`) |
| As a model input | `refunds_90d` (no transform) |

## zone_demand (entity `zone`)

### `zone_orders_today@1` (streaming)

| | |
|---|---|
| Owner | dispatch-ops |
| Status | published 2025-11-24, online |
| dtype / unit | int, orders |
| Window | the current UTC day, by the house clock |
| Definition | Standing orders placed in the zone during the day, as known at the moment (catalog: "Standing order"). Counters kept by the streaming consumer with the handler `featurely/stream/handlers/zone_orders_today_v1.py`, input `count`, aggregation `sum` (ADR 0007) |
| Policy | `zero` |
| ttl / lag | none; streaming versions have no runs |
| Sources | orders |
| Offline definition | none: online only, so training sets and `parity-check` skip it (ADR 0007) |

## Readers by version

From `registry/consumers.yaml`. A reader that is not here may not name the version (H2-consumer-refs).
`external` readers are outside this repository and read the online store directly at the slots
(ADR 0013).

| Consumer | Owner | Reads |
|---|---|---|
| `risk_rules` | risk | `customer_refunds_90d@1`, `customer_avg_basket_30d@1` |
| `risk_order_service` (external, Go) | risk | `customer_refunds_90d@1`, `customer_avg_basket_30d@1` |
| `ops_board` | dispatch-ops | `zone_orders_today@1` |
| `ops_board_web` (external, TypeScript) | dispatch-ops | `zone_orders_today@1` |
| `legacy_csv_export` | analytics | the five customer versions above |
| `basket_propensity` | growth-ml | `customer_avg_basket_30d@1`, `customer_sessions_30d@1`, `customer_days_since_last_order@2`, `customer_refunds_90d@1` |
| `risk_watchlist` | risk | `customer_refunds_90d@1`, `customer_avg_basket_30d@1`, `customer_days_since_last_order@2` |
| `churn_scorer`, `plan_report`, `care_card` | growth-ml, customer-care | none directly: they read files other jobs wrote |
