require "test_helper"
require_relative "../support/factories"

# The partner API's products, customers, invoices, order lines, bulk cancel, audit events and health,
# with the development keys. Lists read the seed's committed rows; everything a test creates is changed
# through the API (writes), so no assertion depends on where a list is read from.
class CatalogueAndAccountsApiTest < ActionDispatch::IntegrationTest
  include Factories

  def auth(token) = { "Authorization" => "Bearer #{token}" }
  def data = response.parsed_body["data"]
  def error_code = response.parsed_body.dig("error", "code")

  test "health answers without a key and names the schema version" do
    get "/api/v1/health"
    assert_response :ok
    assert_equal "ok", data["status"]
    assert_match(/\A\d{14}\z/, data["schema_version"])
  end

  test "an unknown key is refused" do
    get "/api/v1/products", headers: auth("ck_not_a_key")
    assert_response :unauthorized
    get "/api/v1/products", headers: { "Authorization" => "Token ck_alder_dev" }
    assert_response :unauthorized
  end

  test "products are listed by sku, a page at a time" do
    get "/api/v1/products?per=2", headers: auth(customer_token)
    assert_response :ok
    assert_equal 2, data.size
    assert_equal data.map { |p| p["sku"] }.sort, data.map { |p| p["sku"] }
    assert_equal({ "page" => 1, "per" => 2 }, response.parsed_body["meta"])

    get "/api/v1/products?per=2&page=2", headers: auth(customer_token)
    assert_equal 2, response.parsed_body.dig("meta", "page")
  end

  test "per is clamped to 200 and page to at least 1" do
    get "/api/v1/products?per=5000&page=-3", headers: auth(customer_token)
    assert_response :ok
    assert_equal({ "page" => 1, "per" => 200 }, response.parsed_body["meta"])
  end

  test "products can be searched by title" do
    sample = Product.active.order(:sku).first
    word = sample.title.split.first
    get "/api/v1/products", params: { q: word, per: 200 }, headers: auth(customer_token)
    assert_response :ok
    assert_includes data.map { |p| p["sku"] }, sample.sku
    data.each { |p| assert_match(/#{Regexp.escape(word)}/i, p["title"]) }
  end

  test "an unknown product is not found, in the error envelope" do
    get "/api/v1/products/0", headers: auth(customer_token)
    assert_response :not_found
    assert_equal "not_found", error_code
  end

  test "a customer key lists only its own customer; a staff key lists every one" do
    get "/api/v1/customers", headers: auth(customer_token)
    assert_response :ok
    assert_equal ["ALD-0001"], data.map { |c| c["account_code"] }

    get "/api/v1/customers?per=200", headers: auth(staff_token)
    assert_includes data.map { |c| c["account_code"] }, "BRA-0002"
    get "/api/v1/customers?region=south&per=200", headers: auth(staff_token)
    assert(data.all? { |c| c["region"] == "south" })
  end

  test "creating a customer needs a staff key" do
    attrs = { account_code: "NEW-0101", name: "New Leaf Grocers", legal_name: "New Leaf Grocers Ltd",
              email: "orders@newleaf.example", region: "east", status: "active", credit_limit_cents: 0 }
    post "/api/v1/customers", params: { customer: attrs }, headers: auth(customer_token), as: :json
    assert_response :forbidden

    post "/api/v1/customers", params: { customer: attrs }, headers: auth(staff_token), as: :json
    assert_response :created
    assert_equal "NEW-0101", data["account_code"]
    assert Customer.exists?(account_code: "NEW-0101")
  end

  test "an invalid customer is a 422 with its fields" do
    post "/api/v1/customers", params: { customer: { account_code: "bad" } }, headers: auth(staff_token), as: :json
    assert_response :unprocessable_entity
    assert_equal "validation_failed", error_code
    assert response.parsed_body.dig("error", "fields").key?("account_code")
  end

  test "a customer key changes its own contact details but not its status or limit" do
    alder = Customer.find_by!(account_code: "ALD-0001")
    patch "/api/v1/customers/#{alder.id}",
          params: { customer: { contact_name: "Rosa Finch", status: "closed", credit_limit_cents: 9_999_999 } },
          headers: auth(customer_token), as: :json
    assert_response :ok
    alder.reload
    assert_equal "Rosa Finch", alder.contact_name
    assert_equal "active", alder.status
    assert_equal 250_000, alder.credit_limit_cents
  end

  test "a customer key cannot change another customer" do
    other = Customer.find_by!(account_code: "BRA-0002")
    patch "/api/v1/customers/#{other.id}", params: { customer: { contact_name: "Not me" } }, headers: auth(customer_token), as: :json
    assert_response :not_found
    assert_not_equal "Not me", other.reload.contact_name
  end

  test "a staff key changes a customer's limit but never its account code" do
    customer = factory_customer
    patch "/api/v1/customers/#{customer.id}", params: { customer: { credit_limit_cents: 1_000, account_code: "ZZZ-0001" } },
                                               headers: auth(staff_token), as: :json
    assert_response :ok
    customer.reload
    assert_equal 1_000, customer.credit_limit_cents
    assert_not_equal "ZZZ-0001", customer.account_code
  end

  test "invoice filters check their times" do
    get "/api/v1/invoices?issued_after=yesterday", headers: auth(customer_token)
    assert_response :bad_request
    assert_match(/issued_after must be an ISO 8601 time/, response.parsed_body.dig("error", "message"))
  end

  test "a customer key's invoice list holds only its own invoices" do
    get "/api/v1/invoices?per=200&overdue=true", headers: auth(customer_token)
    assert_response :ok
    assert(data.all? { |i| i.dig("customer", "account_code") == "ALD-0001" })
  end

  test "a draft's lines are changed and removed, and its total follows" do
    order = make_order(lines: 2)
    first, second = order.order_lines.to_a
    patch "/api/v1/orders/#{order.id}/lines/#{first.id}", params: { line: { quantity: 7 } }, headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal 7, data["quantity"]
    assert_equal 7 * first.unit_price_cents, data["line_total_cents"]

    delete "/api/v1/orders/#{order.id}/lines/#{second.id}", headers: auth(customer_token)
    assert_response :no_content
    assert_equal 7 * first.unit_price_cents, order.reload.total_cents
    assert_equal [first.id], order.order_lines.pluck(:id)
  end

  test "a submitted order's lines do not change" do
    order = make_order(status: "submitted")
    post "/api/v1/orders/#{order.id}/lines", params: { line: { product_id: Product.first.id, quantity: 1 } },
                                             headers: auth(customer_token), as: :json
    assert_response :conflict
    assert_equal 1, order.order_lines.count
  end

  test "submitting an order twice is a conflict" do
    order = make_order
    post "/api/v1/orders/#{order.id}/submit", headers: auth(customer_token), as: :json
    assert_response :ok
    post "/api/v1/orders/#{order.id}/submit", headers: auth(customer_token), as: :json
    assert_response :conflict
  end

  test "submitting an order without lines is a 422 on lines" do
    order = make_order(lines: 0)
    post "/api/v1/orders/#{order.id}/submit", headers: auth(customer_token), as: :json
    assert_response :unprocessable_entity
    assert response.parsed_body.dig("error", "fields").key?("lines")
  end

  test "bulk cancel needs the flag for a customer key" do
    order = make_order
    post "/api/v1/orders/bulk_cancel", params: { ids: [order.id] }, headers: auth(customer_token), as: :json
    assert_response :forbidden
    assert_equal "draft", order.reload.status

    FeatureFlag.create!(customer: order.customer, name: "bulk_cancel", enabled: true)
    post "/api/v1/orders/bulk_cancel", params: { ids: [order.id] }, headers: auth(customer_token), as: :json
    assert_response :ok
    assert_equal [order.id], data["cancelled"]
    assert_equal "cancelled", order.reload.status
  end

  test "a staff key cancels any customer's orders" do
    order = make_order(account_code: "COR-0003")
    post "/api/v1/orders/bulk_cancel", params: { ids: [order.id] }, headers: auth(staff_token), as: :json
    assert_response :ok
    assert_equal "cancelled", order.reload.status
  end

  test "a picking list needs a staff key" do
    order = make_order(status: "submitted")
    get "/api/v1/orders/#{order.id}/picking_list", headers: auth(customer_token)
    assert_response :forbidden
  end

  test "audit events take a known subject table" do
    get "/api/v1/audit_events?subject_table=api_keys&subject_id=1", headers: auth(staff_token)
    assert_response :bad_request
    get "/api/v1/audit_events?subject_table=orders", headers: auth(staff_token)
    assert_response :bad_request
  end

  test "a customer key reads its own customer's trail and no other's" do
    alder = Customer.find_by!(account_code: "ALD-0001")
    other = Customer.find_by!(account_code: "DUN-0004")
    get "/api/v1/audit_events?subject_table=customers&subject_id=#{alder.id}", headers: auth(customer_token)
    assert_response :ok
    get "/api/v1/audit_events?subject_table=customers&subject_id=#{other.id}", headers: auth(customer_token)
    assert_response :not_found
  end
end
