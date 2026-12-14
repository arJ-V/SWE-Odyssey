# Runbook: pick waves

The warehouse picks submitted orders in waves: one region's orders up to a cut-off, from one printed wave
sheet (shift 0033-pick-waves, ADR 0009).

## The morning plan

The scheduler runs `bin/rails warehouse:plan_waves` at 05:30 for every region. By hand, for one region or
day: `bin/rails 'warehouse:plan_waves[north,YYYY-MM-DD]'`. Orders of customers on hold are left out and listed
("held"). The staff console's equivalent is `POST /staff/waves`.

## Through the day

| Step | Console | What changes |
|---|---|---|
| Print the sheet | `GET /staff/waves/:id/sheet` (`?format=text`), or `bin/rails 'warehouse:sheet[W-20261201-N1]'` | nothing |
| Release | `POST /staff/waves/:id/release` | orders become `picking` |
| Record picks | `POST /staff/waves/:id/picks` | picked quantities, short reasons; stock moves |
| Dispatch | `POST /staff/waves/:id/dispatch` | orders become `shipped` |
| Cancel (before release) | `POST /staff/waves/:id/cancel` | its orders can join another wave |

The sheet lists the walk in bin order, then each order with its customer and lines.

## Short picks

Record the quantity actually picked and a reason. The stock ledger records the movement; the shortfall shows
in `GET /reports/pick_performance`. A product that is short often belongs on the replenishment list (runbook
`stock-count.md`).

## A wave that will not release

The planner and every step take the warehouse's house lock for the wave or region
(`Crateline::Locks.with_lock`), so two people pressing the same button wait for each other rather than
double-picking. A step that seems to hang is usually waiting for another member of staff's step on the same
wave; ask before pressing again.

## Depots

Since shift 0045-wave-depots each wave records the depot that picks it (`pick_waves.depot_id`), the one serving
its region on its pick day (runbook `delivery-slots.md`).
