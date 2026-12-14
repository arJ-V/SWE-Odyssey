require "test_helper"
require_relative "../../support/factories"

module Warehouse
  class ReservationsTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @flour = factory_product
      @oil = factory_product
      @napkins = factory_product
      factory_stock(@flour, on_hand: 30, reserved: 10)
      factory_stock(@oil, on_hand: 8)
    end

    test "reserve takes the stocked lines and runs the block" do
      order = factory_order(@customer, lines: [[@flour, 5], [@oil, 8], [@napkins, 100]])
      ran = false
      Reservations.reserve(order) { ran = true }
      assert ran
      assert_equal 15, reload_stock(@flour).reserved
      assert_equal 8, reload_stock(@oil).reserved
      assert_equal 0, reload_stock(@oil).available
    end

    test "an order of bought-in products only reserves nothing" do
      order = factory_order(@customer, lines: [[@napkins, 3]])
      assert_equal :done, Reservations.reserve(order) { :done }
      assert_nil StockLevel.find_by(product_id: @napkins.id)
    end

    test "a short product refuses the whole order and names each shortage" do
      order = factory_order(@customer, lines: [[@flour, 21], [@oil, 9], [@napkins, 1]])
      ran = false
      error = assert_raises(Reservations::Short) { Reservations.reserve(order) { ran = true } }
      assert_not ran
      assert_equal [@flour.id, @oil.id].sort, error.shortages.map { |s| s[:product_id] }.sort
      assert_equal 20, error.shortages.find { |s| s[:product_id] == @flour.id }[:available]
      assert_match(/not enough stock: /, error.message)
      assert_equal [10, 0], [reload_stock(@flour).reserved, reload_stock(@oil).reserved]
    end

    test "a failure in the block gives the reservation back" do
      order = factory_order(@customer, lines: [[@flour, 5]])
      assert_raises(ActiveRecord::RecordInvalid) do
        Reservations.reserve(order) { order.update!(reference: "") }
      end
      assert_equal 10, reload_stock(@flour).reserved
    end

    test "release gives back an order's cases, never below zero" do
      order = factory_order(@customer, lines: [[@flour, 4], [@flour, 2], [@oil, 3]])
      Reservations.reserve(order) { nil }
      assert_equal [16, 3], [reload_stock(@flour).reserved, reload_stock(@oil).reserved]

      Reservations.release(order)
      assert_equal [10, 0], [reload_stock(@flour).reserved, reload_stock(@oil).reserved]
      Reservations.release(order)
      assert_equal [4, 0], [reload_stock(@flour).reserved, reload_stock(@oil).reserved]
    end

    test "Short reads well in an API error" do
      error = Reservations::Short.new([{ sku: "SKU-00001", product_id: 1, available: 2 },
                                       { sku: "SKU-00002", product_id: 2, available: 0 }])
      assert_equal "not enough stock: SKU-00001 (2 available), SKU-00002 (0 available)", error.message
    end
  end
end
