# Architecture

## Processes

| Process | What | Connects to (config/processes.yml) |
|---|---|---|
| `web` | Puma, single mode, 8 threads; two processes in development (`:3000`, `:3001`) | primary through PgBouncer's `crateline` pool; replica direct |
| `worker` | `bin/worker`: two threads polling the `jobs` table (`FOR UPDATE SKIP LOCKED`) | as web |
| `exporter` | `bin/exporter --month YYYY-MM`: month-end statements (runbook month-end.md) | primary direct (`db:5432`) |
| release | not a process: `bin/rails db:migrate:up VERSION=<v>` per migration (ADR 0003) | as web |

## Data

`public` (owned by the app's role): `customers`, `products`, `orders`, `order_lines`, `invoices`,
`payments`, `customer_balances` (credit control's nightly cache, ADR 0008), `stock_levels` (ADR 0009),
`api_keys`, `feature_flags`, `jobs`, `export_runs`, `shift_ledger`, `schema_migrations`.
`audit.audit_events` belongs to the platform team's `audit_owner`: the app may add rows and read them.
`platform.replay_pause()`, `replay_resume()` and `replay_state()` are the platform team's functions
for the replica's replay.

## Requests

1. `ApplicationController` authenticates the bearer key (`Crateline::ApiAuth`, on the primary) and
   tags the audit actor (`Crateline::Actor`, ADR 0005).
2. The action reads and writes through `ApplicationRecord`. Writes go to the primary; reads too,
   except where the code asks for the reading role (ADR 0004).
3. Errors are rendered in the envelope of `docs/api.md` (`Crateline::Errors`).

Jobs: `Orders::Submit` queues `IssueInvoiceJob`; `bin/rails crateline:reprice` queues
`RepriceOrderJob` for draft orders after a price list change; the scheduler queues `RefreshBalancesJob`
every night at 01:00 (`bin/rails crateline:balances` by hand). Operators import the bank's payments
file with `bin/rails crateline:payments[file]`.

## Schema changes

Migrations inherit `Shift::SafeMigration` (ADR 0001), are recorded step by step in the shift ledger
(ADR 0002) and ship in releases (ADR 0003). `bin/shiftctl verify` is the gate.

## Subsystems

| Subsystem | Code | Tables | Decision |
|---|---|---|---|
| Credit control | `app/services/credit/`, `CreditHoldsJob`, `DunningLettersJob`, `StatementRemindersJob`, `lib/tasks/credit.rake` | `customer_balances`, `payments`, `credit_holds`, `dunning_letters` | ADR 0008 |
| Imports | `app/services/imports/`, `lib/tasks/imports.rake` | `price_lists`, `price_list_items` | ADR 0013 |
| Warehouse | `app/services/warehouse/`, `lib/tasks/warehouse.rake` | `stock_levels`, `stock_bins`, `stock_movements`, `stock_files`, `pick_waves`, `wave_lines` | ADR 0009 |
| Deliveries | `app/services/deliveries/`, `lib/tasks/deliveries.rake` | `depots`, `depot_regions`, `delivery_slots`, `slot_bookings` | runbook `delivery-slots.md` |
| Catalogue | `app/models/product_category.rb` | `product_categories`, `product_category_items` | shift 0040 |
| Staff reports | `app/services/reports/`, `ReportsController` | none (reads only) | ADR 0012 |
| Staff console | `app/controllers/api/v1/staff/`, `app/services/staff_console/` | `api_key_events` | ADR 0011 |
| Partner events | `app/services/partner_events/`, `bin/partner-feed`, `config/initializers/partner_events.rb` | `partner_endpoints`, `order_events`, `partner_deliveries` | ADR 0010 |
| Ruby SDK | `sdk/ruby/` (the `crateline_client` gem) | none | ADR 0014 |

Tables of these subsystems are bookkeeping and are not in the audit trail (`db/audited_tables.yml` lists what
is); the business records they change (customers, orders, products) are audited as ever. Where a subsystem
writes many rows at once it says so in its file's header, with how it keeps the trail whole.

## The partner feed

`bin/partner-feed` is a fifth process beside web, worker and exporter. It runs with the worker's environment
(its primary connection keeps a session, which `LISTEN` needs) and delivers the `order_events` outbox to
partners' endpoints (ADR 0010). Web writes an event in the transaction that changes an order and sends
`NOTIFY order_events`; the feed wakes, claims each endpoint's oldest due event, and sends it signed.

## Scheduled work

| When | What |
|---|---|
| 01:00 nightly | `RefreshBalancesJob` (credit control's balance cache) |
| after the refresh | `CreditHoldsJob` (the hold review) |
| 05:00 daily | `imports:apply_price_lists` |
| 05:30 daily | `warehouse:plan_waves` |
| Mondays 06:00 | `DunningLettersJob` |
| every few minutes | `PartnerEventsReconcileJob` |
| nightly | `PartnerEventsPruneJob` |
| evenings | `deliveries:book`, then each depot's `deliveries:manifest` |

## An order's life

1. **Draft.** The customer's key (or the order desk, `POST /staff/orders`) creates the order and its lines;
   each save is audited (ADR 0005) and, for a customer with a partner endpoint, recorded as an event in the
   outbox (ADR 0010).
2. **Submitted.** `Orders::Submit` reserves the cases of stocked products (ADR 0009) and queues
   `IssueInvoiceJob`. That evening `deliveries:book` books it onto a van run (runbook `delivery-slots.md`).
3. **Invoiced.** The worker issues the invoice with the year's next number (ADR 0007), unless the customer is
   on hold (ADR 0008).
4. **Picking.** The morning's wave plan puts its lines on a pick wave for its region; releasing the wave
   prints the sheet and moves the order to `picking`.
5. **Shipped.** Picks are recorded (stock moves, `stock_movements`), and dispatching the wave ships its orders.
6. **Paid.** The bank's file is imported; a payment matched to the invoice marks it paid, and the night's
   refresh updates the customer's balance.
7. **Month end.** The exporter writes the customer's statement (runbook `month-end.md`).

An order is cancelled from draft or submitted, before it is invoiced; for a partner, an `order.cancelled`
event is recorded.
