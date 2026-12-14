require "test_helper"
require "support/warehouse_helpers"

class WaveSheetTest < ActiveSupport::TestCase
  include WarehouseHelpers

  setup do
    stock!(product(0), on_hand: 30, bin: "C04-2-B", sequence: 30)
    stock!(product(1), on_hand: 30, bin: "A01-1-A", sequence: 10)
    @first = submitted_order(lines: 3, at: 2.hours.ago)
    @second = submitted_order(lines: 1, at: 1.hour.ago)
    @wave = plan_wave
    @sheet = Warehouse::WaveSheet.new(@wave)
  end

  test "the walk lists each product once, in bin order, binless products last" do
    walk = @sheet.walk
    assert_equal walk.map { |r| r[:sku] }.uniq, walk.map { |r| r[:sku] }
    assert_equal [product(1).sku, product(0).sku], walk.first(2).map { |r| r[:sku] }
    assert_equal ["A01-1-A", "C04-2-B"], walk.first(2).map { |r| r[:bin] }
    assert_nil walk.last[:bin]
    first_product = walk.find { |r| r[:sku] == product(0).sku }
    assert_equal first_product[:orders].sum { |o| o[:cases] }, first_product[:cases]
  end

  test "each order is listed with its customer and lines, oldest first" do
    mine = @sheet.orders.select { |o| [@first.id, @second.id].include?(o[:order_id]) }
    assert_equal [@first.reference, @second.reference], mine.map { |o| o[:reference] }
    order = mine.first
    assert_equal "ALD-0001", order[:account_code]
    assert_equal @first.customer.name, order[:customer]
    assert_equal 3, order[:lines].size
    assert_equal 1, order[:crates]
  end

  test "the printable sheet has the header, the walk and every order's lines" do
    text = @sheet.text
    assert_match(/\AWAVE SHEET #{@wave.reference}  NORTH/, text)
    assert_includes text, "A01-1-A   #{product(1).sku}"
    assert_includes text, "#{@first.reference}  ALD-0001 #{@first.customer.name}"
    assert_operator text.index("WALK"), :<, text.index("ORDERS")
    assert_equal @sheet.orders.sum { |o| o[:lines].size }, text.scan("[ ]").size
  end

  test "once picked, the sheet shows what was picked" do
    Warehouse::Waves.release!(@wave, by: "key:1")
    pick_all!(@wave)
    sheet = Warehouse::WaveSheet.new(@wave.reload)
    assert(sheet.walk.all? { |r| r[:picked] == r[:cases] })
    assert_equal "picked", sheet.call[:wave][:status]
  end
end
