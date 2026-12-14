require "test_helper"
require_relative "../support/factories"

# Products are audited by the app (Auditable, db/audited_tables.yml `by: app`): every change is one
# row of the audit trail with what changed and the actor of the request or job.
class ProductTest < ActiveSupport::TestCase
  include Factories

  teardown { Crateline::Current.reset }

  def trail(product) = AuditEvent.for_subject("products", product.id).to_a

  test "sku, title, unit and a positive price are required" do
    product = Product.new(unit: "")
    assert_not product.valid?
    %i[sku title unit price_cents].each { |field| assert product.errors.key?(field), "#{field} should be required" }
  end

  test "a sku is SKU- and five digits, and unique" do
    %w[SKU-123 sku-12345 SKU12345 SKU-123456].each do |sku|
      assert_not Product.new(sku: sku, title: "t", unit: "case", price_cents: 1).valid?, "#{sku} should be refused"
    end
    taken = factory_product
    assert_not Product.new(sku: taken.sku, title: "t", unit: "case", price_cents: 1).valid?
  end

  test "a price is a whole number of cents above zero" do
    product = factory_product
    [0, -5, 9.99].each do |price|
      product.price_cents = price
      assert_not product.valid?, "#{price} should be refused"
    end
  end

  test "active lists only products on sale" do
    on_sale = factory_product
    withdrawn = factory_product(active: false)
    ids = Product.active.pluck(:id)
    assert_includes ids, on_sale.id
    assert_not_includes ids, withdrawn.id
  end

  test "creating a product writes an insert event with its attributes" do
    Crateline::Current.actor = "job:PriceListJob"
    product = factory_product(price_cents: 4_200)
    events = trail(product)
    assert_equal ["insert"], events.map(&:action)
    assert_equal "job:PriceListJob", events.first.actor
    assert_equal product.sku, events.first.changes_made["sku"]
    assert_equal 4_200, events.first.changes_made["price_cents"]
  end

  test "an update writes only the attributes that changed" do
    product = factory_product(price_cents: 1_000)
    Crateline::Current.actor = "key:42"
    product.update!(price_cents: 1_100)
    event = trail(product).last
    assert_equal "update", event.action
    assert_equal "key:42", event.actor
    assert_equal 1_100, event.changes_made["price_cents"]
    assert_not event.changes_made.key?("sku")
  end

  test "a save without changes writes nothing" do
    product = factory_product
    assert_no_difference(-> { trail(product).size }) { product.save! }
  end

  test "destroying a product writes a delete event" do
    product = factory_product
    product.destroy!
    assert_equal %w[insert delete], trail(product).map(&:action)
  end

  test "a product on an order cannot be destroyed" do
    product = factory_product
    factory_order(factory_customer, lines: [[product, 1]])
    assert_not product.destroy
    assert Product.exists?(product.id)
  end

  test "audit events are read-only once written" do
    product = factory_product
    event = trail(product).first
    assert event.readonly?
    assert_raises(ActiveRecord::ReadOnlyRecord) { event.update!(actor: "someone") }
  end
end
