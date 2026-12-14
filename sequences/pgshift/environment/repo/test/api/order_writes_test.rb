require "test_helper"
require_relative "../support/factories"

# Orders written through the partner API with customer and staff keys: who an order belongs to, what may
# change and when, and the errors a client sees. Every request here writes, and every check reads the
# primary.
class OrderWritesApiTest < ActionDispatch::IntegrationTest
  include Factories

  def auth(token) = { "Authorization" => "Bearer #{token}" }
  def error = response.parsed_body["error"]

  test "a customer key's order is its own customer's, whatever the body says" do
    other = Customer.find_by!(account_code: "BRA-0002")
    post "/api/v1/orders", params: { order: { reference: "PO-W-1", customer_id: other.id } }, headers: auth(customer_token), as: :json
    assert_response :created
    order = Order.find(response.parsed_body.dig("data", "id"))
    assert_equal "ALD-0001", order.customer.account_code
    assert_equal "draft", order.status
    assert_equal 0, order.total_cents.to_i
  end

  test "a staff key names the customer of a new order" do
    corvid = Customer.find_by!(account_code: "COR-0003")
    post "/api/v1/orders", params: { order: { reference: "PO-W-2", customer_id: corvid.id } }, headers: auth(staff_token), as: :json
    assert_response :created
    assert_equal "COR-0003", response.parsed_body.dig("data", "customer", "account_code")

    post "/api/v1/orders", params: { order: { reference: "PO-W-3" } }, headers: auth(staff_token), as: :json
    assert_response :bad_request
    assert_equal "bad_request", error["code"]
    assert_match(/customer_id/, error["message"])
  end

  test "a reference is required and unique for the customer" do
    post "/api/v1/orders", params: { order: { reference: "" } }, headers: auth(customer_token), as: :json
    assert_response :bad_request

    existing = make_order
    post "/api/v1/orders", params: { order: { reference: existing.reference } }, headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert_equal "validation_failed", error["code"]
    assert_equal ["has already been taken"], error.dig("fields", "reference")
  end

  test "a reference may be corrected until the order is invoiced" do
    order = make_order(status: "submitted")
    patch "/api/v1/orders/#{order.id}", params: { order: { reference: "PO-W-FIXED" } }, headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal "PO-W-FIXED", order.reload.reference

    invoiced = make_order(status: "submitted", invoiced: true)
    patch "/api/v1/orders/#{invoiced.id}", params: { order: { reference: "PO-W-LATE" } }, headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert_equal ["cannot change once the order is invoiced"], error.dig("fields", "reference")
  end

  test "only the reference can be changed through the order" do
    order = make_order
    patch "/api/v1/orders/#{order.id}", params: { order: { status: "shipped", total_cents: 1 } }, headers: auth(customer_token), as: :json
    assert_response :ok
    order.reload
    assert_equal "draft", order.status
    assert_not_equal 1, order.total_cents
  end

  test "a line for a product that does not exist is a 422" do
    order = make_order
    post "/api/v1/orders/#{order.id}/lines", params: { line: { product_id: 0, quantity: 1 } }, headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert error["fields"].key?("product")
  end

  test "a line needs its parameters" do
    order = make_order
    post "/api/v1/orders/#{order.id}/lines", params: { quantity: 1 }, headers: auth(customer_token), as: :json
    assert_response :bad_request
  end

  test "a customer key cannot add lines to another customer's order" do
    other = make_order(account_code: "DUN-0004")
    post "/api/v1/orders/#{other.id}/lines", params: { line: { product_id: Product.first.id, quantity: 1 } },
                                             headers: auth(customer_token), as: :json
    assert_response :not_found
    assert_equal 1, other.order_lines.count
  end

  test "a staff key adds a line to any customer's draft" do
    order = make_order(account_code: "DUN-0004")
    product = factory_product(price_cents: 420)
    post "/api/v1/orders/#{order.id}/lines", params: { line: { product_id: product.id, quantity: 5 } }, headers: auth(staff_token), as: :json
    assert_response :created
    assert_equal 2_100, response.parsed_body.dig("data", "line_total_cents")
    assert_equal product.sku, response.parsed_body.dig("data", "sku")
  end

  test "submitting a short order lists what is short" do
    product = factory_product
    factory_stock(product, on_hand: 2)
    order = make_order(lines: 0)
    order.order_lines.create!(product: product, quantity: 3)
    post "/api/v1/orders/#{order.id}/submit", headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert_equal ["#{product.sku}: 2 available"], error.dig("fields", "lines")
    assert_match(/not enough stock/, error["message"])
  end

  test "bulk cancel needs ids" do
    post "/api/v1/orders/bulk_cancel", params: {}, headers: auth(staff_token), as: :json
    assert_response :bad_request
  end

  test "a customer key's bulk cancel never reaches another customer's orders" do
    FeatureFlag.create!(customer: Customer.find_by!(account_code: "ALD-0001"), name: "bulk_cancel", enabled: true)
    mine = make_order
    theirs = make_order(account_code: "BRA-0002")
    post "/api/v1/orders/bulk_cancel", params: { ids: [mine.id, theirs.id] }, headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal [mine.id], response.parsed_body.dig("data", "cancelled")
    assert_equal "draft", theirs.reload.status
  end

  test "lines of a cancelled order do not change" do
    order = make_order
    order.update!(status: "cancelled")
    line = order.order_lines.first
    patch "/api/v1/orders/#{order.id}/lines/#{line.id}", params: { line: { quantity: 9 } }, headers: auth(customer_token), as: :json
    assert_response :conflict
    assert_match(/only draft orders change/, error["message"])
    delete "/api/v1/orders/#{order.id}/lines/#{line.id}", headers: auth(customer_token)
    assert_response :conflict
    assert OrderLine.exists?(line.id)
  end
end
