require "test_helper"
require_relative "../support/factories"

class OrderTest < ActiveSupport::TestCase
  include Factories

  setup do
    @customer = factory_customer
    @product = factory_product(price_cents: 1_000)
  end

  test "a reference is required, at most 40 characters, and unique per customer" do
    order = Order.new(customer: @customer, status: "draft", placed_at: Time.current)
    assert_not order.valid?
    assert order.errors.key?(:reference)

    order.reference = "R" * 41
    assert_not order.valid?

    factory_order(@customer, lines: [[@product, 1]], reference: "PO-SAME")
    order.reference = "PO-SAME"
    assert_not order.valid?
    assert_includes order.errors[:reference], "has already been taken"

    other = factory_customer
    assert Order.new(customer: other, reference: "PO-SAME", status: "draft", placed_at: Time.current).valid?
  end

  test "status is one of the known statuses" do
    order = Order.new(customer: @customer, reference: "PO-1", placed_at: Time.current)
    Order::STATUSES.each do |status|
      order.status = status
      assert order.valid?, "#{status} should be valid"
    end
    order.status = "lost"
    assert_not order.valid?
  end

  test "placed_at is required" do
    order = Order.new(customer: @customer, reference: "PO-2", status: "draft")
    assert_not order.valid?
    assert order.errors.key?(:placed_at)
  end

  test "the total is the sum of the lines" do
    second = factory_product(price_cents: 2_550)
    order = factory_order(@customer, lines: [[@product, 3], [second, 2]])
    assert_equal 3 * 1_000 + 2 * 2_550, order.total_cents
    assert_equal 2, order.order_lines.size
  end

  test "lines come back in the order they were added" do
    products = Array.new(3) { factory_product }
    order = factory_order(@customer, lines: products.reverse.map { |p| [p, 1] })
    assert_equal products.reverse.map(&:id), order.reload.order_lines.map(&:product_id)
  end

  test "for_customer scopes to one customer" do
    mine = factory_order(@customer, lines: [[@product, 1]])
    factory_order(factory_customer, lines: [[@product, 1]])
    assert_equal [mine.id], Order.for_customer(@customer.id).pluck(:id)
  end

  test "draft? is true only for drafts" do
    assert Order.new(status: "draft").draft?
    assert_not Order.new(status: "submitted").draft?
  end

  test "the reference may change until the order is invoiced" do
    order = factory_order(@customer, lines: [[@product, 1]], status: "submitted")
    assert order.update(reference: "PO-RENAMED")

    factory_invoice(order)
    order.reload.reference = "PO-AGAIN"
    assert_not order.valid?
    assert_includes order.errors[:reference], "cannot change once the order is invoiced"
  end

  test "an invoiced order cannot be destroyed" do
    order = factory_order(@customer, lines: [[@product, 1]], status: "submitted")
    factory_invoice(order)
    assert_not order.reload.destroy
    assert Order.exists?(order.id)
  end

  test "destroying a draft removes its lines" do
    order = factory_order(@customer, lines: [[@product, 1], [factory_product, 2]])
    line_ids = order.order_lines.map(&:id)
    order.destroy!
    assert_empty OrderLine.where(id: line_ids)
  end
end

class OrderLineTest < ActiveSupport::TestCase
  include Factories

  setup do
    @order = factory_order(factory_customer, lines: [])
    @product = factory_product(price_cents: 799)
  end

  test "a line takes the product's price and computes its total" do
    line = @order.order_lines.create!(product: @product, quantity: 4)
    assert_equal 799, line.unit_price_cents
    assert_equal 3_196, line.line_total_cents
  end

  test "a line keeps the price it was given" do
    line = @order.order_lines.create!(product: @product, quantity: 2, unit_price_cents: 650)
    assert_equal 1_300, line.line_total_cents
  end

  test "a changed quantity recomputes the line total at the line's own price" do
    line = @order.order_lines.create!(product: @product, quantity: 1)
    @product.update!(price_cents: 999)
    line.update!(quantity: 3)
    assert_equal 799, line.unit_price_cents
    assert_equal 2_397, line.line_total_cents
  end

  test "quantity is a whole number from 1 to 10,000" do
    [0, -1, 10_001, 1.5].each do |quantity|
      line = @order.order_lines.build(product: @product, quantity: quantity)
      assert_not line.valid?, "#{quantity} should be refused"
      assert line.errors.key?(:quantity)
    end
    assert @order.order_lines.build(product: @product, quantity: 10_000).valid?
  end

  test "a line without a product has no price" do
    line = @order.order_lines.build(quantity: 1)
    assert_not line.valid?
    assert line.errors.key?(:product)
    assert line.errors.key?(:unit_price_cents)
  end

  test "saving a line touches its order" do
    before = @order.updated_at
    travel 1.minute do
      @order.order_lines.create!(product: @product, quantity: 1)
      assert_operator @order.reload.updated_at, :>, before
    end
  end
end
