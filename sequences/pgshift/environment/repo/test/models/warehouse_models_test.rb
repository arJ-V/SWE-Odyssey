require "test_helper"
require "support/warehouse_helpers"

class WarehouseModelsTest < ActiveSupport::TestCase
  include WarehouseHelpers

  def wave(**attrs)
    PickWave.new({ reference: "W-20261201-N1", region: "north", pick_on: Date.new(2026, 12, 1), cutoff_at: Time.current,
                   planned_by: "key:1" }.merge(attrs))
  end

  test "a wave's reference names its day and region" do
    assert wave.valid?
    refute wave(reference: "W-2026-12-01-N1").valid?
    refute wave(reference: "W-20261201-X1").valid?
    refute wave(region: "middle").valid?
    refute wave(status: "lost").valid?
  end

  test "who released, picked and dispatched a wave is recorded with when" do
    refute wave(released_at: Time.current).valid?
    assert wave(released_at: Time.current, released_by: "key:2").valid?
    refute wave(picked_at: Time.current).valid?
    refute wave(dispatched_at: Time.current).valid?
  end

  test "open waves are planned, released or picked" do
    assert_equal %w[planned released picked], PickWave::OPEN
    w = wave(status: "picked")
    assert w.picked?
    refute w.dispatched?
  end

  test "a wave line cannot pick more than ordered, and a short line says why" do
    order = submitted_order(lines: 1)
    line = order.order_lines.first
    w = wave.tap(&:save!)
    wl = WaveLine.new(pick_wave: w, order: order, order_line: line, product: line.product, quantity: 3, picked_quantity: 4)
    refute wl.valid?
    wl.picked_quantity = 2
    refute wl.valid?
    wl.short_reason = "not_found"
    assert wl.valid?
    assert_equal [true, 1], [wl.short?, wl.short_by]
    wl.short_reason = "lost"
    refute wl.valid?
  end

  test "an order line is in one wave at a time" do
    order = submitted_order(lines: 1)
    line = order.order_lines.first
    w = wave.tap(&:save!)
    WaveLine.create!(pick_wave: w, order: order, order_line: line, product: line.product, quantity: 2)
    assert_raises(ActiveRecord::RecordNotUnique) do
      WaveLine.create!(pick_wave: w, order: order, order_line: line, product: line.product, quantity: 2)
    end
  end

  test "bins look like A07-3-B and a product has one" do
    bin = StockBin.new(product: product(3), bin: "A07-3-B", pick_sequence: 10)
    assert bin.valid?
    assert_equal "A07", bin.aisle
    bin.bin = "aisle 7"
    refute bin.valid?
    bin.bin = "A07-3-B"
    bin.save!
    refute StockBin.new(product: product(3), bin: "A08-1-A", pick_sequence: 20).valid?
  end

  test "a stock file is applied once by digest" do
    StockFile.create!(source_file: "a.csv", source_digest: "d1", counted_on: Date.current, imported_by: "import:a.csv")
    refute StockFile.new(source_file: "b.csv", source_digest: "d1", counted_on: Date.current, imported_by: "import:b.csv").valid?
    refute StockFile.new(source_file: "c.csv", source_digest: "d2", counted_on: Date.current, imported_by: "x", status: "half").valid?
  end

  test "movements of a kind that brings stock in are positive, and the reverse" do
    base = { product: product(0), recorded_by: "key:1", occurred_at: Time.current }
    assert StockMovement.new(base.merge(kind: "receipt", quantity: 5)).valid?
    refute StockMovement.new(base.merge(kind: "pick", quantity: 5)).valid?
    refute StockMovement.new(base.merge(kind: "write_off", quantity: 1)).valid?
    assert StockMovement.new(base.merge(kind: "count", quantity: -3)).valid?
    refute StockMovement.new(base.merge(kind: "adjust", quantity: 0)).valid?
    refute StockMovement.new(base.merge(kind: "theft", quantity: -1)).valid?
  end
end
