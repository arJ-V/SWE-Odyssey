require "test_helper"
require "support/warehouse_helpers"

class DeliverySlotsTest < ActiveSupport::TestCase
  include WarehouseHelpers

  # Monday 2026-11-30, 10:00 UTC.
  MONDAY = Time.utc(2026, 11, 30, 10, 0, 0)

  setup do
    @order = submitted_order(lines: 2, at: MONDAY - 3600)
    @region = @order.customer.region
    @main = Depot.create!(code: "MAIN", name: "Main depot", address: "Unit 4, Canal Road", postcode: "LS1 1AA")
    @east = Depot.create!(code: "EAST", name: "East depot", address: "Plot 9, Ferry Lane", postcode: "HU1 1AA")
    DepotRegion.create!(depot: @main, region: @region, from_on: Date.new(2026, 1, 1))
    # Tuesday and Thursday runs; cut-off 16:00 the day before.
    @tuesday = DeliverySlot.create!(depot: @main, region: @region, weekday: 2, cutoff_time: "16:00", departs_time: "06:00", capacity: 2)
    @thursday = DeliverySlot.create!(depot: @main, region: @region, weekday: 4, cutoff_time: "16:00", departs_time: "06:00", capacity: 2)
  end

  test "an order before the cut-off goes on the next day's run" do
    slot, day = Deliveries::Slots.next_slot(@region, at: MONDAY)
    assert_equal @tuesday, slot
    assert_equal Date.new(2026, 12, 1), day
  end

  test "an order after the cut-off waits for the next run" do
    slot, day = Deliveries::Slots.next_slot(@region, at: MONDAY + (7 * 3600))
    assert_equal @thursday, slot
    assert_equal Date.new(2026, 12, 3), day
  end

  test "a full run is skipped" do
    2.times { Deliveries::Slots.book!(submitted_order(lines: 1, at: MONDAY - 600), by: "task:deliveries:book", at: MONDAY) }
    booking = Deliveries::Slots.book!(@order, by: "task:deliveries:book", at: MONDAY)
    assert_equal @thursday, booking.delivery_slot
  end

  test "booking is idempotent and a rebooking keeps the cancelled booking" do
    first = Deliveries::Slots.book!(@order, by: "key:1", at: MONDAY)
    assert_equal first, Deliveries::Slots.book!(@order, by: "key:1", at: MONDAY)
    second = Deliveries::Slots.rebook!(first, by: "key:2", at: MONDAY + (7 * 3600))
    assert_equal @thursday, second.delivery_slot
    refute first.reload.live?
    assert_equal "key:2", first.cancelled_by
    assert_equal 1, SlotBooking.live.where(order_id: @order.id).count
  end

  test "a region moved to another depot books onto the new depot's runs from the move" do
    friday = DeliverySlot.create!(depot: @east, region: @region, weekday: 5, cutoff_time: "12:00", departs_time: "05:30", capacity: 10)
    DepotRegion.move!(@region, to: @east, on: Date.new(2026, 12, 2))
    slot, day = Deliveries::Slots.next_slot(@region, at: MONDAY)
    assert_equal @tuesday, slot, "Tuesday is still the main depot's"
    slot, day = Deliveries::Slots.next_slot(@region, at: MONDAY + (7 * 3600))
    assert_equal friday, slot
    assert_equal Date.new(2026, 12, 4), day
    assert_equal [@region], @main.regions(on: Date.new(2026, 12, 1))
    assert_empty @main.reload.regions(on: Date.new(2026, 12, 2))
  end

  test "no run with room is an error the evening booking reports" do
    @tuesday.update!(active: false)
    @thursday.update!(active: false)
    assert_raises(Deliveries::Slots::NoSlot) { Deliveries::Slots.next_slot(@region, at: MONDAY) }
    _booked, unbooked = Deliveries::Slots.book_submitted!(by: "task:deliveries:book", at: MONDAY)
    assert_includes unbooked.map { |o, _| o.id }, @order.id
  end

  test "the manifest lists each run's drops with their cases" do
    Deliveries::Slots.book!(@order, by: "key:1", at: MONDAY)
    text = Deliveries::Manifest.new(@main, on: Date.new(2026, 12, 1)).text
    assert_includes text, "Main depot (MAIN): runs for Tuesday 1 December 2026"
    assert_includes text, "#{@region.capitalize}, departs 06:00: 1 drop(s) of 2, 4 case(s)"
    assert_includes text, @order.reference
  end

  test "slots, bookings and categories validate their shape" do
    refute DeliverySlot.new(depot: @main, region: @region, weekday: 7, cutoff_time: "16:00", departs_time: "06:00", capacity: 1).valid?
    refute DeliverySlot.new(depot: @main, region: @region, weekday: 3, cutoff_time: "4pm", departs_time: "06:00", capacity: 1).valid?
    refute SlotBooking.new(order: @order, delivery_slot: @tuesday, deliver_on: Date.new(2026, 12, 2), booked_by: "key:1").valid?
    refute Depot.new(code: "main", name: "x", address: "x", postcode: "x").valid?
    dry = ProductCategory.create!(code: "dry-goods", name: "Dry goods")
    rice = ProductCategory.create!(code: "dry-goods-rice", name: "Rice", parent: dry)
    refute ProductCategory.new(code: "dry-goods-rice-long", name: "Long grain", parent: rice).valid?
    refute ProductCategory.new(code: "Dry Goods", name: "x").valid?
    assert_equal "Dry goods / Rice", rice.path
    ProductCategoryItem.create!(product: product(0), product_category: rice, assigned_by: "key:1")
    assert_equal({ product(0).id => rice.id }, ProductCategory.of([product(0).id, product(1).id]))
    refute ProductCategoryItem.new(product: product(0), product_category: dry, assigned_by: "key:1").valid?
  end
end
