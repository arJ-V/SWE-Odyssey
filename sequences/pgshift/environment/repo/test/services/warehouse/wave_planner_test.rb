require "test_helper"
require "support/warehouse_helpers"

class WavePlannerTest < ActiveSupport::TestCase
  include WarehouseHelpers

  test "a region's submitted orders before the cut-off go into a wave with their lines" do
    first = submitted_order(lines: 2)
    second = submitted_order(lines: 3)
    later = submitted_order(at: 1.hour.from_now)
    other_region = submitted_order(account_code: "BRA-0002")
    draft = make_order(status: "draft")

    wave = plan_wave(region: "north")

    assert_equal "planned", wave.status
    assert_match(/\AW-\d{8}-N\d+\z/, wave.reference)
    orders = wave.wave_lines.map(&:order_id).uniq
    assert_includes orders, first.id
    assert_includes orders, second.id
    [later, other_region, draft].each { |o| refute_includes orders, o.id }
    mine = wave.wave_lines.select { |l| [first.id, second.id].include?(l.order_id) }
    assert_equal 5, mine.size
    assert_equal wave.wave_lines.sum(&:quantity), wave.cases_count
    assert_equal "submitted", first.reload.status, "planning does not start picking"
  end

  test "an order is planned once; a cancelled wave gives its orders back" do
    order = submitted_order
    wave = plan_wave
    assert_includes wave.wave_lines.map(&:order_id), order.id
    again = Warehouse::WavePlanner.call(region: "north", pick_on: Date.current, cutoff_at: Time.current, by: "key:1")
    refute_includes again.waves.flat_map { |w| w.wave_lines.map(&:order_id) }, order.id

    Warehouse::Waves.cancel!(wave, by: "key:1")
    assert_equal "cancelled", wave.reload.status
    replanned = plan_wave
    assert_includes replanned.wave_lines.map(&:order_id), order.id
    refute_equal wave.reference, replanned.reference
  end

  test "orders of a customer on hold are held back and listed" do
    customer = Customer.find_by!(account_code: "COR-0003")
    order = submitted_order(account_code: "COR-0003")
    customer.update!(status: "on_hold")
    plan = Warehouse::WavePlanner.call(region: "east", pick_on: Date.current, cutoff_at: Time.current, by: "key:1")
    assert_includes plan.held.map { |h| h[:order_id] }, order.id
    refute_includes plan.waves.flat_map { |w| w.wave_lines.map(&:order_id) }, order.id
  end

  test "waves are split by cases without splitting an order" do
    orders = Array.new(3) { submitted_order(account_code: "DUN-0004", lines: 2) }
    plan = Warehouse::WavePlanner.call(region: "west", pick_on: Date.current, cutoff_at: Time.current, by: "key:1", max_cases: 4)
    mine = plan.waves.select { |w| (w.wave_lines.map(&:order_id) & orders.map(&:id)).any? }
    assert_equal 3, mine.size
    mine.each { |w| assert_equal 1, w.wave_lines.map(&:order_id).uniq.size }
    assert_equal mine.map(&:reference).uniq.size, mine.size
  end

  test "references count up per region and day" do
    date = Date.new(2026, 12, 1)
    PickWave.create!(reference: "W-20261201-S1", region: "south", pick_on: date, cutoff_at: Time.current, planned_by: "key:1")
    assert_equal "W-20261201-S2", PickWave.next_reference("south", date)
    assert_equal "W-20261201-N1", PickWave.next_reference("north", date)
  end

  test "an unknown region is refused" do
    assert_raises(ArgumentError) { Warehouse::WavePlanner.new(region: "middle", by: "key:1") }
  end
end
