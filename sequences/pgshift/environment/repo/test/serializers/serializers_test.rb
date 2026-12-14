require "test_helper"
require_relative "../support/factories"

# The API's JSON shapes (docs/api.md). Each test checks the fields a client relies on are there with
# the right values; a serializer may add fields without breaking these.
class SerializersTest < ActiveSupport::TestCase
  include Factories

  def assert_fields(expected, json)
    missing = expected.map(&:to_sym) - json.keys
    assert_empty missing, "missing fields: #{missing.join(', ')}"
  end

  setup do
    @customer = factory_customer(contact_name: "Ida Marsh", contact_phone: "+44 113 496 0000")
    @product = factory_product(price_cents: 2_995, unit: "case")
    @order = factory_order(@customer, lines: [[@product, 3]], status: "submitted", reference: "PO-SER-1")
  end

  test "a product" do
    json = ProductSerializer.one(@product)
    assert_fields %w[id sku title unit price_cents active], json
    assert_equal 2_995, json[:price_cents]
    assert_equal true, json[:active]
    assert_equal [json], ProductSerializer.many([@product])
  end

  test "a customer, in full and embedded" do
    json = CustomerSerializer.one(@customer)
    assert_fields %w[id account_code legal_name email region contact_name contact_phone status credit_limit_cents created_at updated_at], json
    assert_equal "Ida Marsh", json[:contact_name]
    assert_equal 500_000, json[:credit_limit_cents]

    embedded = CustomerSerializer.embedded(@customer)
    assert_fields %w[id account_code], embedded
    assert_not embedded.key?(:email)
    assert_not embedded.key?(:credit_limit_cents)
  end

  test "an order with its lines, and in a list without them" do
    json = OrderSerializer.one(@order)
    assert_fields %w[id reference status placed_at submitted_at total_cents customer updated_at lines], json
    assert_equal "PO-SER-1", json[:reference]
    assert_equal 8_985, json[:total_cents]
    assert_equal @customer.account_code, json[:customer][:account_code]

    line = json[:lines].sole
    assert_fields %w[id product_id sku title quantity unit_price_cents line_total_cents], line
    assert_equal [@product.sku, 3, 2_995, 8_985], line.values_at(:sku, :quantity, :unit_price_cents, :line_total_cents)

    listed = OrderSerializer.many([@order]).sole
    assert_not listed.key?(:lines)
    assert_equal json[:id], listed[:id]
  end

  test "an invoice names its order and customer" do
    invoice = factory_invoice(@order, issued_at: Time.utc(2026, 7, 1, 8))
    json = InvoiceSerializer.one(invoice)
    assert_fields %w[id number status issued_at due_on total_cents order_id order_reference customer downloaded_at], json
    assert_equal "PO-SER-1", json[:order_reference]
    assert_equal Date.new(2026, 7, 31), json[:due_on]
    assert_nil json[:downloaded_at]
    assert_equal @customer.id, json[:customer][:id]
  end

  test "an audit event shows what changed" do
    Crateline::Current.actor = "key:7"
    @product.update!(title: "Renamed line")
    event = AuditEvent.for_subject("products", @product.id).last
    json = AuditEventSerializer.one(event)
    assert_fields %w[id subject_table subject_id action actor changed occurred_at], json
    assert_equal "products", json[:subject_table]
    assert_equal "Renamed line", json[:changed]["title"]
  ensure
    Crateline::Current.reset
  end
end
