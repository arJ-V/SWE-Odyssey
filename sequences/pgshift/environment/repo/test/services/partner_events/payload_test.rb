require "test_helper"

# The payload partners' systems parse (PartnerEvents::Payload): its fields are a contract, changed only
# with the payload's version and the SDK.
class PartnerEventsPayloadTest < ActiveSupport::TestCase
  test "an order's payload has the contract's fields" do
    order = make_order(lines: 2, status: "submitted")
    payload = PartnerEvents::Payload.order(order)
    assert_equal "2026-09", payload[:version]
    o = payload[:order]
    assert_equal %i[id reference status placed_at submitted_at total_cents currency customer lines], o.keys
    assert_equal %i[id account_code name], o[:customer].keys
    assert_equal %i[sku title unit quantity unit_price_cents line_total_cents], o[:lines].first.keys
    assert_equal order.total_cents, o[:lines].sum { |l| l[:line_total_cents] }
    assert_match(/\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z\z/, o[:placed_at])
  end
end
