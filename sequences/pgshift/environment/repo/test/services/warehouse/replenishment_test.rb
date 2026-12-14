require "test_helper"
require "support/warehouse_helpers"

class ReplenishmentTest < ActiveSupport::TestCase
  include WarehouseHelpers

  setup do
    StockLevel.delete_all
    @today = Date.new(2026, 11, 30)
    @low = stock!(product(0), on_hand: 12, reserved: 4, bin: "A01-1-A", reorder_level: 10, reorder_cases: 60)
    @fast = stock!(product(1), on_hand: 40, bin: "A01-2-A", sequence: 20, reorder_level: 5, reorder_cases: 30)
    @fine = stock!(product(2), on_hand: 200, bin: "A01-3-A", sequence: 30, reorder_level: 5, reorder_cases: 30)
    # 280 cases of @fast picked over the 28 days: 10 a day, so 40 free cases last 4 days.
    StockMovement.create!(product_id: @fast.product_id, kind: "pick", quantity: -280, recorded_by: "key:1",
                          occurred_at: Time.utc(2026, 11, 20, 10))
  end

  test "products at or below their reorder level, or running out within the lead time, are listed" do
    lines = Warehouse::Replenishment.call(today: @today)
    assert_equal [@fast.product_id, @low.product_id], lines.map(&:product_id)
    fast, low = lines
    assert_equal [10.0, 4, "runs out within 5 days"], [fast.daily_cases, fast.days_left, fast.reason]
    assert_equal 210 - 40, fast.order_cases, "enough for 21 days at the rate"
    assert_equal ["below reorder level", 60], [low.reason, low.order_cases]
  end

  test "picks outside the window do not count" do
    StockMovement.where(product_id: @fast.product_id).update_all(occurred_at: Time.utc(2026, 9, 1))
    assert_equal [@low.product_id], Warehouse::Replenishment.call(today: @today).map(&:product_id)
  end
end
