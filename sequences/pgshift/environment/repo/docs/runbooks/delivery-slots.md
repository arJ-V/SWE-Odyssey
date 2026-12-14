# Runbook: depots, delivery slots and manifests

Orders go out on van runs: a depot's run to one region on one weekday (shifts 0042-depots,
0043-delivery-slots, 0044-slot-bookings, 0047-slot-capacity). `Deliveries::Slots`
(`app/services/deliveries/slots.rb`) books each submitted order onto the first active run to its customer's
region, within two weeks, whose cut-off it makes and which has room that day. The cut-off is the run's
`cutoff_time` on the day before the run.

## The evening booking

`bin/rails deliveries:book` books every submitted order without a live booking and prints each run's count.
Orders it cannot book are printed as `NOT BOOKED <reference>: <reason>`; the usual reason is that every run of
the next two weeks is full or inactive. Tell the transport planner, who adds capacity or a run.

Booking is idempotent: an order with a live booking keeps it.

## The manifest

`bin/rails 'deliveries:manifest[MAIN,YYYY-MM-DD]'` prints a depot's runs for a day, each with its drops in
booking order and the cases per drop (`Deliveries::Manifest`). Drivers get it the evening before.

## Rebooking an order

A van off the road or an order that missed its run: `Deliveries::Slots.rebook!(booking, by: "task:deliveries:rebook")` in `bin/rails runner`
cancels the booking (it stays, with `cancelled_at` and `cancelled_by`, so the old manifest
reads the same) and books the order again from now.

## Moving a region to another depot

`bin/rails 'deliveries:move_region[east,EAST,YYYY-MM-DD]'` closes the region's current `depot_regions` row on
that date and opens one for the new depot. Bookings for days from the move go to the new depot's runs; earlier
days keep theirs. Before the move:

1. Create the new depot's runs for the region (`delivery_slots`), active.
2. Mark the old depot's runs for the region inactive from the move date's first run.
3. Run the move, then `deliveries:book`, and compare both depots' manifests for the first day.

Waves record the depot that picks them (`pick_waves.depot_id`, shift 0045-wave-depots).

## Capacity

A run's `capacity` is the number of drops its van takes. Counting live bookings for a run and day uses the
partial index of shift 0047. Two bookings made at the same moment can take a run one drop over its capacity;
the transport planner checks the manifest of any run within a drop of full.
