require "test_helper"
require "support/partner_helpers"

class PartnerEventsApiTest < ActionDispatch::IntegrationTest
  include PartnerHelpers

  test "a partner catches up on its own events after a cursor" do
    endpoint!
    endpoint!("BRA-0002")
    order = submit!(make_order)
    submit!(make_order(account_code: "BRA-0002"))
    get "/api/v1/partner_events?limit=1", headers: auth(customer_token)
    assert_response :ok
    first = response.parsed_body
    assert_equal ["order.created"], first["data"].map { |e| e["type"] }
    assert first.dig("meta", "more")
    get "/api/v1/partner_events?after=#{first['data'].first['id']}", headers: auth(customer_token)
    data = response.parsed_body["data"]
    assert_equal ["order.submitted"], data.map { |e| e["type"] }
    assert_equal order.id, data.first.dig("data", "order", "id")
    refute response.parsed_body.dig("meta", "more")
  end

  test "only customer keys with an endpoint read partner events" do
    get "/api/v1/partner_events", headers: auth(customer_token)
    assert_response :not_found
    get "/api/v1/partner_events", headers: auth
    assert_response :forbidden
  end
end
