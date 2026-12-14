require "test_helper"
require "support/partner_helpers"
require "support/credit_helpers"

class StaffConsoleApiTest < ActionDispatch::IntegrationTest
  include PartnerHelpers
  include CreditHelpers

  test "search by account code or the start of the name, with filters" do
    get "/api/v1/staff/customers?q=ald-0001", headers: auth
    assert_equal ["ALD-0001"], response.parsed_body["data"].map { |c| c["account_code"] }
    name = customer("BRA-0002").name
    get "/api/v1/staff/customers", params: { q: name[0, 4].downcase }, headers: auth
    assert_includes response.parsed_body["data"].map { |c| c["account_code"] }, "BRA-0002"
    endpoint!("COR-0003")
    get "/api/v1/staff/customers?partner=true", headers: auth
    assert_equal ["COR-0003"], response.parsed_body["data"].map { |c| c["account_code"] }
  end

  test "one customer's account at a glance" do
    c = customer
    balance!(c, outstanding: 12_345)
    get "/api/v1/staff/customers/#{c.id}", headers: auth
    assert_response :ok
    data = response.parsed_body["data"]
    assert_equal 12_345, data.dig("balance", "outstanding_cents")
    assert_equal ["alder-dev"], data["keys"].map { |k| k["label"] }
    assert_nil data["partner_endpoint"]
  end

  test "opening an account makes its code from the name" do
    post "/api/v1/staff/customers", params: { customer: { name: "Quayside Larder", legal_name: "Quayside Larder Ltd",
                                                          email: "orders@quayside.example", region: "west" } }, headers: auth, as: :json
    assert_response :created
    assert_match(/\AQUA-\d{4}\z/, response.parsed_body.dig("data", "account_code"))
    assert_equal "active", response.parsed_body.dig("data", "status")
  end

  test "closing is refused while the customer owes money or has open orders, then revokes its keys" do
    c = customer("DUN-0004")
    balance!(c, outstanding: 500)
    post "/api/v1/staff/customers/#{c.id}/close", params: { reason: "ceased trading" }, headers: auth, as: :json
    assert_response :conflict
    balance!(c, outstanding: 0)
    order = make_order(account_code: "DUN-0004")
    post "/api/v1/staff/customers/#{c.id}/close", params: { reason: "ceased trading" }, headers: auth, as: :json
    assert_response :conflict
    order.update!(status: "cancelled")
    post "/api/v1/staff/customers/#{c.id}/close", params: { reason: "ceased trading" }, headers: auth, as: :json
    assert_response :ok
    assert_equal "closed", c.reload.status
    assert_empty c.api_keys
    post "/api/v1/staff/customers/#{c.id}/reopen", headers: auth, as: :json
    assert_equal "active", c.reload.status
  end

  test "a credit limit change is the customer's audited update, and its history reads the trail" do
    c = customer
    put "/api/v1/staff/customers/#{c.id}/credit_limit", params: { credit_limit_cents: 1_500_000 }, headers: auth, as: :json
    assert_response :ok
    assert_equal 1_500_000, c.reload.credit_limit_cents
    get "/api/v1/staff/customers/#{c.id}/credit_limit/history", headers: auth
    latest = response.parsed_body["data"].first
    assert_equal 1_500_000, latest["credit_limit_cents"]
    assert_equal "key:#{ApiKey.find_by!(label: 'ops-dev').id}", latest["actor"]
    put "/api/v1/staff/customers/#{c.id}/credit_limit", params: { credit_limit_cents: -1 }, headers: auth, as: :json
    assert_response :unprocessable_entity
  end

  test "the order desk lists, shows and cancels, and the partner hears of the cancel" do
    endpoint!
    order = submit!(make_order(lines: 2))
    get "/api/v1/staff/orders?status=submitted&customer_id=#{order.customer_id}", headers: auth
    assert_includes response.parsed_body["data"].map { |o| o["id"] }, order.id
    get "/api/v1/staff/orders?status=lost", headers: auth
    assert_response :bad_request
    post "/api/v1/staff/orders/#{order.id}/cancel", params: { reason: "customer phoned" }, headers: auth, as: :json
    assert_response :ok
    get "/api/v1/staff/orders/#{order.id}", headers: auth
    data = response.parsed_body["data"]
    assert_equal "cancelled", data["status"]
    assert_equal %w[order.created order.submitted order.cancelled], data["partner_events"].map { |e| e["event_type"] }
    post "/api/v1/staff/orders/#{order.id}/cancel", params: { reason: "again" }, headers: auth, as: :json
    assert_response :conflict
  end

  test "registering an endpoint shows its secret once; events can be sent again" do
    c = customer("BRA-0002")
    post "/api/v1/staff/customers/#{c.id}/partner_endpoint", params: { endpoint: { url: "https://till.example/hook" } }, headers: auth, as: :json
    assert_response :created
    endpoint_id = response.parsed_body.dig("data", "id")
    assert_match(/\Awhsec_/, response.parsed_body.dig("data", "secret"))
    get "/api/v1/staff/partner_endpoints/#{endpoint_id}", headers: auth
    refute response.parsed_body["data"].key?("secret")
    assert_equal 0, response.parsed_body.dig("data", "health", "pending")
    post "/api/v1/staff/customers/#{c.id}/partner_endpoint", params: { endpoint: { url: "https://till.example/other" } }, headers: auth, as: :json
    assert_response :conflict
    event = OrderEvent.for_order(make_order(account_code: "BRA-0002").id).first
    event.update!(state: "dead", attempts: OrderEvent::MAX_ATTEMPTS)
    get "/api/v1/staff/order_events?state=dead&partner_endpoint_id=#{endpoint_id}", headers: auth
    assert_equal [event.id], response.parsed_body["data"].map { |e| e["id"] }
    post "/api/v1/staff/order_events/#{event.id}/redeliver", headers: auth, as: :json
    assert_response :ok
    assert_equal "pending", event.reload.state
    post "/api/v1/staff/partner_endpoints/#{endpoint_id}/pause", params: { reason: "partner upgrading" }, headers: auth, as: :json
    post "/api/v1/staff/order_events/#{event.id}/redeliver", headers: auth, as: :json
    assert_response :conflict
  end
  test "the order desk exports what it lists as CSV" do
    order = submit!(make_order(lines: 2))
    get "/api/v1/staff/orders/export?customer_id=#{order.customer_id}", headers: auth
    assert_response :ok
    assert_equal "text/csv", response.media_type
    header, *rows = response.body.lines.map(&:chomp)
    assert_equal "order_id,reference,status,placed_at,submitted_at,account_code,customer_name,region,total_cents", header
    assert(rows.any? { |r| r.start_with?("#{order.id},#{order.reference},submitted,") })
  end

  test "partner delivery stats and an account's activity" do
    endpoint!
    get "/api/v1/staff/partner_endpoints/stats?days=3", headers: auth
    assert_response :ok
    assert_equal 3, response.parsed_body.dig("meta", "days")
    assert_equal ["ALD-0001"], response.parsed_body["data"].map { |r| r["account_code"] }
    get "/api/v1/staff/customers/#{customer.id}/activity?kind=key", headers: auth
    assert_response :ok
    assert_includes response.parsed_body.dig("meta", "kinds"), "key"
  end
  test "an order taken on the phone is placed, submitted and heard by the partner" do
    endpoint!
    sku = Product.where(active: true).order(:id).first.sku
    post "/api/v1/staff/orders", params: { order: { customer_id: customer.id, reference: "PHONE-1", submit: true,
                                                    lines: [{ sku: sku.downcase, quantity: 3 }] } }, headers: auth, as: :json
    assert_response :created
    data = response.parsed_body["data"]
    assert_equal ["submitted", 3], [data["status"], data["lines"].first["quantity"]]
    assert_equal %w[order.created order.submitted], OrderEvent.for_order(data["id"]).map(&:event_type)
    post "/api/v1/staff/orders", params: { order: { customer_id: customer.id, reference: "PHONE-2", lines: [{ sku: "SKU-NOPE", quantity: 1 }] } },
                                 headers: auth, as: :json
    assert_response :unprocessable_entity
    assert_equal ["SKU-NOPE is not sold"], response.parsed_body.dig("error", "fields", "lines")
  end

  test "credit control applies the limit review for the customers it picked" do
    c = customer
    c.update!(credit_limit_cents: 1_000_000)
    hold = Credit::Holds.place!(c, reason: "manual", by: "key:9")
    Credit::Holds.release!(hold, by: "key:9", note: "cheque cleared")
    other = customer("BRA-0002")
    post "/api/v1/staff/credit_limits/apply", params: { customer_ids: [c.id, other.id, 0] }, headers: auth, as: :json
    assert_response :ok
    data = response.parsed_body["data"]
    assert_equal [["ALD-0001", 750_000]], data["applied"].map { |a| [a["account_code"], a["to_cents"]] }
    assert_equal 750_000, c.reload.credit_limit_cents
    assert_includes data["skipped"].map { |s| s["customer_id"] }, 0
  end
  test "a backfill for a new partner needs a date and records the orders it found" do
    e = endpoint!
    order = submit!(make_order)
    post "/api/v1/staff/partner_endpoints/#{e.id}/backfill", headers: auth, as: :json
    assert_response :bad_request
    post "/api/v1/staff/partner_endpoints/#{e.id}/backfill", params: { since: 1.day.ago.iso8601 }, headers: auth, as: :json
    assert_response :ok
    assert_equal({ "order.submitted" => 1 }, response.parsed_body.dig("data", "by_type"))
    assert_equal "order.submitted", OrderEvent.for_order(order.id).last.event_type
  end
end
