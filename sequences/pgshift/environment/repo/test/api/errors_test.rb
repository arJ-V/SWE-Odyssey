require "test_helper"

# The API's error envelope (docs/api.md, "Errors"): every failure is {"error": {"code", "message",
# "fields"}} with the code's HTTP status, whatever raised it.
class ErrorsApiTest < ActionDispatch::IntegrationTest
  def auth(token = customer_token) = { "Authorization" => "Bearer #{token}" }

  def assert_error(status, code)
    assert_response status
    body = response.parsed_body
    assert_equal %w[error], body.keys
    assert_equal code, body.dig("error", "code")
    assert body["error"].key?("message")
    assert_kind_of Hash, body.dig("error", "fields")
    assert_equal "application/json", response.media_type
  end

  test "401 without a key, with a malformed header, or with a revoked token" do
    get "/api/v1/customers"
    assert_error 401, "unauthorized"
    get "/api/v1/customers", headers: { "Authorization" => "Bearer" }
    assert_error 401, "unauthorized"
    get "/api/v1/customers", headers: { "Authorization" => "Bearer ck_#{'0' * 24}" }
    assert_error 401, "unauthorized"
  end

  test "403 for a staff-only action with a customer key" do
    post "/api/v1/customers", params: { customer: { account_code: "XYZ-0001" } }, headers: auth, as: :json
    assert_error 403, "forbidden"
    assert_equal "a staff key is required", response.parsed_body.dig("error", "message")
  end

  test "404 for a missing record" do
    patch "/api/v1/orders/0", params: { order: { reference: "x" } }, headers: auth, as: :json
    assert_error 404, "not_found"
    get "/api/v1/invoices/0", headers: auth
    assert_error 404, "not_found"
  end

  test "400 for a missing parameter or a bad time" do
    patch "/api/v1/customers/#{Customer.find_by!(account_code: 'ALD-0001').id}", params: { other: 1 }, headers: auth, as: :json
    assert_error 400, "bad_request"
    get "/api/v1/orders?placed_after=last-tuesday", headers: auth
    assert_error 400, "bad_request"
    assert_equal({ "placed_after" => ["is not a time"] }, response.parsed_body.dig("error", "fields"))
  end

  test "422 lists every field that failed" do
    post "/api/v1/customers", params: { customer: { account_code: "bad", email: "nope", region: "mars" } },
                              headers: auth(staff_token), as: :json
    assert_error 422, "validation_failed"
    fields = response.parsed_body.dig("error", "fields")
    %w[account_code email region legal_name].each { |f| assert fields.key?(f), "#{f} should be reported" }
  end

  test "409 for a change an order's state forbids" do
    order = make_order(status: "submitted")
    post "/api/v1/orders/#{order.id}/submit", headers: auth, as: :json
    assert_error 409, "conflict"
  end

  test "an unknown audit subject is a 400 that names it" do
    get "/api/v1/audit_events?subject_table=jobs&subject_id=1", headers: auth(staff_token)
    assert_error 400, "bad_request"
    assert_match(/jobs/, response.parsed_body.dig("error", "message"))
  end
end
