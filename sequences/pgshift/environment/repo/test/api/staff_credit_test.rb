require "test_helper"
require "support/credit_helpers"

class StaffCreditApiTest < ActionDispatch::IntegrationTest
  include CreditHelpers

  def auth(token = staff_token) = { "Authorization" => "Bearer #{token}" }

  test "credit control places and lifts a hold" do
    c = customer("DUN-0004")
    post "/api/v1/staff/customers/#{c.id}/holds", params: { hold: { reason: "over_limit", note: "big order run" } }, headers: auth, as: :json
    assert_response :created
    hold = response.parsed_body["data"]
    assert_equal "over_limit", hold["reason"]
    assert_equal "on_hold", c.reload.status
    get "/api/v1/staff/holds?customer_id=#{c.id}", headers: auth
    assert_equal [hold["id"]], response.parsed_body["data"].map { |h| h["id"] }
    post "/api/v1/staff/holds/#{hold['id']}/release", params: { note: "paid" }, headers: auth, as: :json
    assert_response :ok
    assert_equal "active", c.reload.status
    post "/api/v1/staff/holds/#{hold['id']}/release", headers: auth, as: :json
    assert_response :conflict
  end

  test "a hold needs a reason credit control may give" do
    post "/api/v1/staff/customers/#{customer.id}/holds", params: { hold: { reason: "legacy" } }, headers: auth, as: :json
    assert_response :unprocessable_entity
    assert response.parsed_body.dig("error", "fields").key?("reason")
  end

  test "customer keys cannot reach credit control" do
    get "/api/v1/staff/holds", headers: auth(customer_token)
    assert_response :forbidden
    get "/api/v1/staff/aged_debt", headers: auth(customer_token)
    assert_response :forbidden
  end

  test "the hold review lists holds due and candidates" do
    c = customer("COR-0003")
    Credit::Holds.place!(c, reason: "dispute", by: "key:7", review_on: Date.current)
    get "/api/v1/staff/holds/review", headers: auth
    assert_response :ok
    assert_includes response.parsed_body.dig("data", "due_for_review").map { |h| h["account_code"] }, "COR-0003"
  end

  test "the dunning preview, the letters and a letter's PDF" do
    c = customer
    overdue_invoice(overdue_days: 12, lines: 3)
    get "/api/v1/staff/dunning/preview", headers: auth
    assert_response :ok
    planned = response.parsed_body["data"].find { |p| p["account_code"] == "ALD-0001" }
    assert_equal "reminder", planned["stage"]
    letter = Credit::Dunning.new(customer_ids: [c.id]).run!(by: "key:1").first
    get "/api/v1/staff/dunning?customer_id=#{c.id}", headers: auth
    assert_equal [letter.id], response.parsed_body["data"].map { |l| l["id"] }
    get "/api/v1/staff/dunning/#{letter.id}", headers: auth
    assert_includes response.parsed_body.dig("data", "text"), "PAYMENT REMINDER"
    get "/api/v1/staff/dunning/#{letter.id}/pdf", headers: auth
    assert_response :ok
    assert_equal "application/pdf", response.media_type
  end

  test "the aged-debt view" do
    balance!(customer, outstanding: 70_000, overdue: 30_000, oldest_due_on: Date.current - 40)
    get "/api/v1/staff/aged_debt?min_overdue_cents=1", headers: auth
    assert_response :ok
    line = response.parsed_body["data"].find { |l| l["account_code"] == "ALD-0001" }
    assert_equal 70_000, line["outstanding_cents"]
    assert_operator response.parsed_body.dig("meta", "customers"), :>=, 1
  end

  test "unmatched payments and matching one by hand" do
    invoice = overdue_invoice(overdue_days: 3)
    payment = Payment.create!(customer: customer, amount_cents: invoice.total_cents, received_on: Date.current,
                              bank_reference: "T-#{SecureRandom.hex(4)}")
    get "/api/v1/staff/payments?unmatched=true&customer_id=#{customer.id}", headers: auth
    assert_includes response.parsed_body["data"].map { |p| p["id"] }, payment.id
    post "/api/v1/staff/payments/#{payment.id}/allocate", params: { invoice_number: "INV-1999-000001" }, headers: auth, as: :json
    assert_response :unprocessable_entity
    post "/api/v1/staff/payments/#{payment.id}/allocate", params: { invoice_number: invoice.number }, headers: auth, as: :json
    assert_response :ok
    assert_equal "paid", response.parsed_body.dig("data", "invoice_status")
  end

  test "credit control notes a review date on an open hold" do
    hold = Credit::Holds.place!(customer, reason: "dispute", by: "key:7")
    patch "/api/v1/staff/holds/#{hold.id}", params: { hold: { note: "call back Friday", review_on: (Date.current + 4).iso8601 } },
                                            headers: auth, as: :json
    assert_response :ok
    assert_equal "call back Friday", hold.reload.note
    patch "/api/v1/staff/holds/#{hold.id}", params: { hold: { review_on: "soon" } }, headers: auth, as: :json
    assert_response :unprocessable_entity
  end

  test "a live statement of account, as JSON and as a PDF" do
    c = customer
    open = overdue_invoice(overdue_days: 15)
    Payment.create!(customer: c, amount_cents: 500, received_on: Date.current - 2, bank_reference: "T-#{SecureRandom.hex(4)}")
    get "/api/v1/staff/dunning/statement/#{c.id}", headers: auth
    assert_response :ok
    data = response.parsed_body["data"]
    assert_includes data["open_invoices"].map { |i| i["number"] }, open.number
    assert_equal c.name, data["name"]
    assert_equal data["outstanding_cents"], data["buckets"].values.sum
    get "/api/v1/staff/dunning/statement/#{c.id}?format=pdf", headers: auth
    assert_equal "application/pdf", response.media_type
  end

  test "payments that would settle an invoice" do
    invoice = overdue_invoice(overdue_days: 3)
    payment = Payment.create!(customer: customer, amount_cents: invoice.total_cents, received_on: Date.current,
                              bank_reference: "T-#{SecureRandom.hex(4)}")
    get "/api/v1/staff/payments/suggestions?invoice_number=#{invoice.number}", headers: auth
    assert_response :ok
    assert_equal payment.id, response.parsed_body["data"].first["id"]
  end
end
