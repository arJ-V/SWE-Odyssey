require "test_helper"
require "support/partner_helpers"

class StaffKeysApiTest < ActionDispatch::IntegrationTest
  include PartnerHelpers

  def customer(code = "ALD-0001") = Customer.find_by!(account_code: code)

  test "a key issued in the console works on the very next request, and its token is never stored" do
    post "/api/v1/staff/customers/#{customer.id}/keys", params: { key: { label: "alder-till-2", note: "new till" } }, headers: auth, as: :json
    assert_response :created
    token = response.parsed_body.dig("data", "token")
    assert_match(/\Ack_\h{40}\z/, token)
    get "/api/v1/orders", headers: auth(token)
    assert_response :ok
    key_id = ApiKey.find_by!(label: "alder-till-2").id
    event = ApiKeyEvent.for_key(key_id).sole
    assert_equal ["issue", "key:#{ApiKey.find_by!(label: 'ops-dev').id}", "new till"], [event.action, event.actor, event.note]
    refute_includes ApiKeyEvent.where(api_key_id: key_id).to_a.to_json, token
  end

  test "rotating keeps the key and its id; the old token stops at once" do
    key = ApiKey.find_by!(label: "corvid-dev")
    post "/api/v1/staff/keys/#{key.id}/rotate", params: { note: "token shared by mistake" }, headers: auth, as: :json
    assert_response :ok
    token = response.parsed_body.dig("data", "token")
    assert_equal key.id, response.parsed_body.dig("data", "id")
    get "/api/v1/orders", headers: auth("ck_corvid_dev")
    assert_response :unauthorized
    get "/api/v1/orders", headers: auth(token)
    assert_response :ok
    assert_equal %w[rotate], ApiKeyEvent.for_key(key.id).pluck(:action)
    get "/api/v1/staff/keys/#{key.id}", headers: auth(token)
    assert_response :forbidden
    get "/api/v1/staff/keys/#{key.id}", headers: auth
    assert_equal ["rotate"], response.parsed_body.dig("data", "log").map { |e| e["action"] }
  end

  test "a revoked key stops at once and stays in the log" do
    key = ApiKey.find_by!(label: "dunmore-dev")
    delete "/api/v1/staff/keys/#{key.id}", params: { note: "store sold" }, headers: auth, as: :json
    assert_response :ok
    get "/api/v1/orders", headers: auth("ck_dunmore_dev")
    assert_response :unauthorized
    get "/api/v1/staff/keys/events?api_key_id=#{key.id}", headers: auth
    assert_equal [["revoke", "dunmore-dev"]], response.parsed_body["data"].map { |e| [e["action"], e["label"]] }
  end

  test "a staff key cannot revoke itself, and labels are checked" do
    me = ApiKey.find_by!(label: "ops-dev")
    delete "/api/v1/staff/keys/#{me.id}", headers: auth, as: :json
    assert_response :conflict
    post "/api/v1/staff/customers/#{customer.id}/keys", params: { key: { label: "Bad Label!" } }, headers: auth, as: :json
    assert_response :unprocessable_entity
  end

  test "customer keys cannot reach the console" do
    get "/api/v1/staff/customers/#{customer.id}/keys", headers: auth(customer_token)
    assert_response :forbidden
    post "/api/v1/staff/keys", params: { key: { label: "sneaky" } }, headers: auth(customer_token), as: :json
    assert_response :forbidden
  end

  test "a customer's keys and the staff keys are listed without their digests" do
    get "/api/v1/staff/customers/#{customer.id}/keys", headers: auth
    assert_equal ["alder-dev"], response.parsed_body["data"].map { |k| k["label"] }
    refute response.parsed_body["data"].first.key?("token_digest")
    get "/api/v1/staff/keys?kind=staff", headers: auth
    assert_includes response.parsed_body["data"].map { |k| k["label"] }, "ops-dev"
  end
end
