require "test_helper"

class OrdersApiTest < ActionDispatch::IntegrationTest
  def auth(token) = { "Authorization" => "Bearer #{token}" }

  test "a key is required" do
    get "/api/v1/orders"
    assert_response :unauthorized
    assert_equal "unauthorized", response.parsed_body.dig("error", "code")
  end

  # crateline_test holds the development seed's customers and products but no committed orders, so the
  # list may be empty: whatever it holds is the key's own customer's. Another customer's order cannot be
  # changed through the key; its own can.
  test "a customer key sees only its own orders" do
    get "/api/v1/orders?per=200", headers: auth(customer_token)
    assert_response :ok
    customers = response.parsed_body["data"].map { |o| o.dig("customer", "account_code") }.uniq
    assert_empty customers - ["ALD-0001"]

    other = make_order(account_code: "BRA-0002")
    patch "/api/v1/orders/#{other.id}", params: { order: { reference: "PO-NOT-MINE" } }, headers: auth(customer_token), as: :json
    assert_response :not_found
    assert_not_equal "PO-NOT-MINE", other.reload.reference

    own = make_order
    patch "/api/v1/orders/#{own.id}", params: { order: { reference: "PO-MINE" } }, headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal "ALD-0001", response.parsed_body.dig("data", "customer", "account_code")
  end

  test "create a draft, add a line, submit it" do
    post "/api/v1/orders", params: { order: { reference: "PO-T-#{SecureRandom.hex(4)}" } }, headers: auth(customer_token), as: :json
    assert_response :created
    id = response.parsed_body.dig("data", "id")
    post "/api/v1/orders/#{id}/lines", params: { line: { product_id: Product.first.id, quantity: 3 } }, headers: auth(customer_token), as: :json
    assert_response :created
    post "/api/v1/orders/#{id}/submit", headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal "submitted", response.parsed_body.dig("data", "status")
    assert Job.where(job_class: "IssueInvoiceJob").where("arguments->>'order_id' = ?", id.to_s).exists?
  end

  test "validation errors carry their fields" do
    order = make_order
    post "/api/v1/orders/#{order.id}/lines", params: { line: { product_id: Product.first.id, quantity: 0 } }, headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert response.parsed_body.dig("error", "fields").key?("quantity")
  end
end
