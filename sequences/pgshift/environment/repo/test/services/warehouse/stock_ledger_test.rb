require "test_helper"
require "support/warehouse_helpers"

class StockLedgerTest < ActiveSupport::TestCase
  include WarehouseHelpers

  setup do
    @level = stock!(product(2), on_hand: 20, reserved: 5)
    @id = @level.product_id
  end

  def on_hand = StockLevel.find(@id).on_hand

  test "a delivery adds cases and is recorded with its delivery note" do
    m = Warehouse::StockLedger.receive!(@id, cases: 12, delivery_note: "DN-410001", by: "key:3")
    assert_equal 32, on_hand
    assert_equal ["receipt", 12, "DN-410001", "key:3"], [m.kind, m.quantity, m.reference, m.recorded_by]
  end

  test "a write-off takes only free cases and needs a reason" do
    assert_raises(Warehouse::StockLedger::Refused) { Warehouse::StockLedger.write_off!(@id, cases: 16, reason: "crushed", by: "key:3") }
    assert_raises(Warehouse::StockLedger::Refused) { Warehouse::StockLedger.write_off!(@id, cases: 1, reason: "", by: "key:3") }
    m = Warehouse::StockLedger.write_off!(@id, cases: 15, reason: "out of date", by: "key:3")
    assert_equal [-15, 5], [m.quantity, on_hand]
  end

  test "returns add cases back" do
    Warehouse::StockLedger.returned!(@id, cases: 2, reference: "RET-02001", by: "key:3")
    assert_equal 22, on_hand
  end

  test "a correction sets on hand and records the difference" do
    m = Warehouse::StockLedger.set_on_hand!(@id, on_hand: 17, reason: "recounted aisle C", by: "key:3")
    assert_equal ["adjust", -3, 17], [m.kind, m.quantity, on_hand]
    assert_nil Warehouse::StockLedger.set_on_hand!(@id, on_hand: 17, reason: "again", by: "key:3")
  end

  test "stock never goes below zero, and the refused movement is not kept" do
    assert_raises(Warehouse::StockLedger::Refused) do
      Warehouse::StockLedger.move!(@id, kind: "adjust", quantity: -21, by: "key:3", at: Time.current)
    end
    assert_equal 20, on_hand
    assert_empty StockMovement.for_product(@id)
  end

  test "products without a stock level have no movements" do
    unstocked = product(5)
    StockLevel.where(product_id: unstocked.id).delete_all
    assert_raises(Warehouse::StockLedger::NotStocked) do
      Warehouse::StockLedger.receive!(unstocked.id, cases: 1, delivery_note: "DN-1", by: "key:3")
    end
  end

  test "the movement's sign must follow its kind" do
    m = StockMovement.new(product_id: @id, kind: "receipt", quantity: -1, recorded_by: "key:3", occurred_at: Time.current)
    refute m.valid?
    assert m.errors[:quantity].any?
  end

  test "two changes at once add up (update_all on the row, not a read and a write)" do
    Warehouse::StockLedger.receive!(@id, cases: 4, delivery_note: "DN-1", by: "key:3")
    stale = StockLevel.find(@id)
    Warehouse::StockLedger.receive!(@id, cases: 6, delivery_note: "DN-2", by: "key:3")
    assert_equal 24, stale.on_hand
    assert_equal 30, on_hand
  end
end
