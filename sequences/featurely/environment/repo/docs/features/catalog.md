# Feature catalog

What each served feature means. The registry (`registry/features/`) has the definitions; this page is
what a model owner reads before using one. Money is in minor units (cents); averages of money are
float64 minor units.

## customer_core (per customer)

| Feature | Versions | Meaning |
|---|---|---|
| `customer_avg_basket_30d` | 1 | Average amount of the orders the customer placed in the 30 days before the cutoff. Missing: 4150.0, the median basket when version 1 was published |
| `customer_days_since_last_order` | 1 (deprecated, offline), 2 | Whole days from the customer's last order to the cutoff. Missing (never ordered): 365 |
| `customer_sessions_30d` | 1 | App sessions started in the 30 days before the cutoff |
| `customer_support_tickets_90d` | 1 | Support tickets opened in the 90 days before the cutoff |

## customer_refunds (per customer)

| Feature | Versions | Meaning |
|---|---|---|
| `customer_refunds_90d` | 1 | Refunds issued to the customer in the 90 days before the cutoff, partial or full |

## zone_demand (per delivery zone)

| Feature | Versions | Meaning |
|---|---|---|
| `zone_orders_today` | 1 (streaming) | Standing orders placed in the zone during the current UTC day, as known at the moment |

## Glossary

- **Cutoff.** The instant a batch feature's daily run is computed as of: 00:00Z of each UTC day.
  A run uses what had landed before its cutoff.
- **Run.** The values of one feature version at one cutoff, one per entity with activity in the
  window. An entity without activity has no value in the run.
- **Standing order.** An order that has been placed and not cancelled, as known at the moment: an
  order stops being standing when its cancellation is known.
- **Member profile.** A family-plan member's own profile, id `<owner>:<n>`; a customer of its own.
- **Window.** The period a feature looks back over, ending at the cutoff (batch) or now
  (streaming).
