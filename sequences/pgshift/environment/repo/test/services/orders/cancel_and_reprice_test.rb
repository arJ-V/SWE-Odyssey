require "test_helper"
require_relative "../../support/factories"

module Orders
  class BulkCancelTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @stocked = factory_product
      factory_stock(@stocked, on_hand: 20)
    end

    test "drafts and uninvoiced submitted orders are cancelled; the rest are left" do
      draft = factory_order(@customer, lines: [[@stocked, 1]])
      submitted = factory_order(@customer, lines: [[@stocked, 1]], status: "submitted")
      invoiced = factory_order(@customer, lines: [[@stocked, 1]], status: "submitted")
      factory_invoice(invoiced)
      shipped = factory_order(@customer, lines: [[@stocked, 1]], status: "shipped")

      cancelled = BulkCancel.call(ids: [draft.id, submitted.id, invoiced.id, shipped.id])

      assert_equal [draft.id, submitted.id].sort, cancelled.sort
      assert_equal %w[cancelled cancelled submitted shipped], [draft, submitted, invoiced, shipped].map { |o| o.reload.status }
    end

    test "cancelling a submitted order gives back its reservation" do
      order = factory_order(@customer, lines: [[@stocked, 5]])
      Submit.call(order)
      assert_equal 5, reload_stock(@stocked).reserved
      BulkCancel.call(ids: [order.id])
      assert_equal 0, reload_stock(@stocked).reserved
    end

    test "a draft's cancel touches no reservation" do
      reload_stock(@stocked).update!(reserved: 3)
      order = factory_order(@customer, lines: [[@stocked, 2]])
      BulkCancel.call(ids: [order.id])
      assert_equal 3, reload_stock(@stocked).reserved
    end

    test "a customer's call cancels only its own orders" do
      mine = factory_order(@customer, lines: [[@stocked, 1]])
      theirs = factory_order(factory_customer, lines: [[@stocked, 1]])
      assert_equal [mine.id], BulkCancel.call(ids: [mine.id, theirs.id], customer_id: @customer.id)
      assert_equal "draft", theirs.reload.status
    end

    test "repeated ids count once and unknown ids are ignored" do
      order = factory_order(@customer, lines: [[@stocked, 1]])
      assert_equal [order.id], BulkCancel.call(ids: [order.id, order.id, 0])
    end

    test "at most MAX ids are taken from one call" do
      ids = Array.new(BulkCancel::MAX) { |i| -(i + 1) }
      order = factory_order(@customer, lines: [[@stocked, 1]])
      assert_not_includes BulkCancel.call(ids: ids + [order.id]), order.id
      assert_equal "draft", order.reload.status
    end
  end

  class RepriceTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @dear = factory_product(price_cents: 1_000)
      @cheap = factory_product(price_cents: 200)
    end

    test "a draft's lines move to today's prices and its total follows" do
      order = factory_order(@customer, lines: [[@dear, 2], [@cheap, 5]])
      @dear.update!(price_cents: 1_100)
      Reprice.call(order)
      order.reload
      assert_equal [1_100, 200], order.order_lines.map(&:unit_price_cents)
      assert_equal [2_200, 1_000], order.order_lines.map(&:line_total_cents)
      assert_equal 3_200, order.total_cents
    end

    test "a submitted order keeps the prices it was submitted at" do
      order = factory_order(@customer, lines: [[@dear, 1]], status: "submitted")
      @dear.update!(price_cents: 1_500)
      Reprice.call(order)
      assert_equal 1_000, order.reload.order_lines.first.unit_price_cents
      assert_equal 1_000, order.total_cents
    end

    test "nothing changes when the prices have not" do
      order = factory_order(@customer, lines: [[@dear, 1]])
      stamp = order.order_lines.first.updated_at
      Reprice.call(order)
      assert_equal stamp, order.reload.order_lines.first.updated_at
    end

    test "the reprice job reprices the order it names" do
      order = factory_order(@customer, lines: [[@cheap, 10]])
      @cheap.update!(price_cents: 250)
      RepriceOrderJob.new.run(order_id: order.id)
      assert_equal 2_500, order.reload.total_cents
    end
  end

  class PickingListTest < ActiveSupport::TestCase
    include Factories

    test "lines are listed by sku with their units and quantities" do
      customer = factory_customer
      later = factory_product(sku: "SKU-99998", title: "Oat milk 6x1l", unit: "tray")
      earlier = factory_product(sku: "SKU-99997", title: "Rye flour 16kg", unit: "sack")
      order = factory_order(customer, lines: [[later, 3], [earlier, 12]], status: "submitted",
                                      placed_at: Time.utc(2026, 9, 14, 7, 5))
      list = PickingList.call(order)

      assert_equal %w[SKU-99997 SKU-99998], list[:lines].map { |l| l[:sku] }
      assert_equal [12, 3], list[:lines].map { |l| l[:quantity] }
      assert_equal order.reference, list[:reference]
      assert_equal customer.account_code, list[:customer][:account_code]
      text = list[:text].lines.map(&:rstrip)
      assert_equal "PICKING LIST #{order.reference}", text.first
      assert_includes text, "Placed: 2026-09-14 07:05"
      assert_includes text, "SKU-99997    12 x sack         Rye flour 16kg"
      assert_includes text, "SKU-99998     3 x tray         Oat milk 6x1l"
    end
  end
end
