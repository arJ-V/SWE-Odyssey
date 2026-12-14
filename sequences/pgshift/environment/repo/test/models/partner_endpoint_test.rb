require "test_helper"
require "support/partner_helpers"

class PartnerEndpointTest < ActiveSupport::TestCase
  include PartnerHelpers

  test "an endpoint needs an http(s) URL and known event types" do
    e = PartnerEndpoint.new(customer: Customer.first, url: "ftp://pos.example/x", secret: "whsec_x", created_by: "key:1",
                            event_types: %w[order.submitted order.lost])
    refute e.valid?
    assert e.errors[:url].any?
    assert_match(/order\.lost/, e.errors[:event_types].join)
  end

  test "one endpoint per customer" do
    endpoint!
    assert_raises(ActiveRecord::RecordInvalid) { endpoint!(url: "https://other.example/hook") }
  end

  test "an empty list takes every type; the staff view hides the secret" do
    e = endpoint!
    assert(PartnerEndpoint::EVENT_TYPES.all? { |t| e.takes?(t) })
    json = e.as_staff_json
    refute json.key?(:secret)
    assert_equal "...#{e.secret.last(4)}", json[:secret_hint]
  end

  test "rotating the secret, pausing and resuming" do
    e = endpoint!
    old = e.secret
    refute_equal old, e.rotate_secret!
    assert e.secret_rotated_at
    e.pause!("partner upgrading")
    assert_nil PartnerEndpoint.taking(e.customer_id, "order.created")
    e.resume!
    assert_equal e, PartnerEndpoint.taking(e.customer_id, "order.created")
  end

  test "removing an endpoint gives up its pending events" do
    e = endpoint!
    make_order
    PartnerEvents::Endpoints.remove!(e)
    assert_equal %w[dead], e.order_events.pluck(:state).uniq
    refute e.reload.active
    assert_equal "removed by staff", e.paused_reason
  end
end
