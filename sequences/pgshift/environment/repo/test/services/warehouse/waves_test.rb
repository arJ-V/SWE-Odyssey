require "test_helper"
require "support/warehouse_helpers"

class WavesTest < ActiveSupport::TestCase
  include WarehouseHelpers

  setup do
    @stocked = stock!(product(0), on_hand: 50, reserved: 4, bin: "A01-1-A")
    @order = submitted_order(lines: 2)
    @wave = plan_wave
  end

  test "release starts picking every order of the wave" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    assert_equal "released", @wave.reload.status
    assert_equal "key:7", @wave.released_by
    assert_equal "picking", @order.reload.status
  end

  test "an order cancelled since planning is dropped at release" do
    @order.update!(status: "cancelled")
    dropped = Warehouse::Waves.release!(@wave, by: "key:7")
    assert_includes dropped, @order.id
    refute_includes @wave.wave_lines.reload.map(&:order_id), @order.id
    assert_equal "cancelled", @order.reload.status
  end

  test "a wave is released once" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    error = assert_raises(Warehouse::Waves::Refused) { Warehouse::Waves.release!(@wave, by: "key:7") }
    assert_match(/is released, not planned/, error.message)
  end

  test "picking the last line moves stock: on hand by what was picked, reservations by what was ordered" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    line = @wave.wave_lines.reload.find { |l| l.product_id == @stocked.product_id && l.order_id == @order.id }
    others = @wave.wave_lines.select { |l| l.product_id == @stocked.product_id }
    ordered = others.sum(&:quantity)
    pick_all!(@wave, short: { line.id => [line.quantity - 1, "damaged"] })

    assert_equal "picked", @wave.reload.status
    level = StockLevel.find(@stocked.product_id)
    assert_equal 50 - (ordered - 1), level.on_hand
    assert_equal [4 - ordered, 0].max, level.reserved
    movement = @wave.stock_movements.sole
    assert_equal ["pick", -(ordered - 1), @wave.reference], [movement.kind, movement.quantity, movement.reference]
    assert line.reload.short?
  end

  test "a short line needs a reason" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    line = @wave.wave_lines.reload.first
    assert_raises(ActiveRecord::RecordInvalid) { Warehouse::Waves.record_picks!(@wave, { line.id => [0, nil] }, by: "key:7") }
  end

  test "picks may come in parts; the wave is picked when the last line is in" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    first, *rest = @wave.wave_lines.reload.to_a
    Warehouse::Waves.record_picks!(@wave, { first.id => [first.quantity, nil] }, by: "key:7")
    assert_equal "released", @wave.reload.status
    Warehouse::Waves.record_picks!(@wave, rest.to_h { |l| [l.id, [l.quantity, nil]] }, by: "key:8")
    assert_equal "picked", @wave.reload.status
    assert_equal "key:8", @wave.picked_by
  end

  test "lines of another wave are refused" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    assert_raises(Warehouse::Waves::Refused) { Warehouse::Waves.record_picks!(@wave, { -1 => [1, nil] }, by: "key:7") }
  end

  test "dispatch ships the wave's orders" do
    Warehouse::Waves.release!(@wave, by: "key:7")
    pick_all!(@wave)
    Warehouse::Waves.dispatch!(@wave, by: "key:9")
    assert_equal "dispatched", @wave.reload.status
    assert_equal "shipped", @order.reload.status
  end

  test "the orders' changes are in the audit trail; the wave's are not" do
    Crateline::Actor.tag!("key:7")
    Warehouse::Waves.release!(@wave, by: "key:7")
    events = AuditEvent.for_subject("orders", @order.id).to_a
    changes = events.map { |e| e.changes_made.is_a?(String) ? JSON.parse(e.changes_made) : e.changes_made }
    assert(changes.any? { |c| c["status"] == "picking" })
    assert_empty AuditEvent.where(subject_table: %w[pick_waves wave_lines stock_movements])
  ensure
    Crateline::Actor.reset!
  end
end
