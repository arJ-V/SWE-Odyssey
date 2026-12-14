require "test_helper"
require_relative "../support/factories"
require_relative "../support/partner_helpers"

# The partner outbox row: its states, the envelope partners receive and the staff view of it.
class OrderEventTest < ActiveSupport::TestCase
  include Factories
  include PartnerHelpers

  setup do
    @customer = factory_customer
    @endpoint = PartnerEndpoint.create!(customer: @customer, url: "https://till.example/orders", event_types: [], active: true,
                                        secret: PartnerEndpoint.new_secret, created_by: "key:1")
    @order = factory_order(@customer, lines: [[factory_product, 2]])
  end

  def event(**attrs)
    OrderEvent.create!({ order: @order, customer: @customer, partner_endpoint: @endpoint, event_type: PartnerEndpoint::EVENT_TYPES.first,
                         state: "pending", payload: { "order" => { "id" => @order.id } }, next_attempt_at: Time.current }.merge(attrs))
  end

  test "an event's type and state come from fixed lists" do
    assert_not OrderEvent.new(order: @order, customer: @customer, partner_endpoint: @endpoint, event_type: "order.lost", state: "pending").valid?
    assert_not OrderEvent.new(order: @order, customer: @customer, partner_endpoint: @endpoint,
                              event_type: PartnerEndpoint::EVENT_TYPES.first, state: "sleeping").valid?
  end

  test "the envelope wraps the recorded payload with the event's id, type and time" do
    e = event
    envelope = e.envelope
    assert_equal "evt_#{e.id}", envelope[:id]
    assert_equal e.public_id, envelope[:id]
    assert_equal e.event_type, envelope[:type]
    assert_equal({ "order" => { "id" => @order.id } }, envelope[:data])
    assert_match(/\A\d{4}-\d\d-\d\dT\d\d:\d\d:\d\d\.\d{3}Z\z/, envelope[:created_at])
  end

  test "the staff view shows the next attempt only while the event is pending" do
    pending = event
    assert pending.as_staff_json[:next_attempt_at]
    delivered = event(state: "delivered", delivered_at: Time.current)
    assert_nil delivered.as_staff_json[:next_attempt_at]
    assert_equal "delivered", delivered.as_staff_json[:state]
  end

  test "scopes find pending and dead events, and an order's events in order" do
    first = event
    dead = event(state: "dead", last_error: "HTTP 500")
    other_order = factory_order(@customer, lines: [[factory_product, 1]])
    event(order: other_order)
    assert_includes OrderEvent.pending, first
    assert_not_includes OrderEvent.pending, dead
    assert_equal [dead], OrderEvent.dead.where(partner_endpoint_id: @endpoint.id).to_a
    assert_equal [first.id, dead.id], OrderEvent.for_order(@order.id).where(id: [first.id, dead.id]).pluck(:id)
  end

  test "an endpoint takes every type when it lists none, else only those it lists" do
    assert(PartnerEndpoint::EVENT_TYPES.all? { |t| @endpoint.takes?(t) })
    @endpoint.update!(event_types: [PartnerEndpoint::EVENT_TYPES.last])
    assert @endpoint.takes?(PartnerEndpoint::EVENT_TYPES.last)
    assert_not @endpoint.takes?(PartnerEndpoint::EVENT_TYPES.first) if PartnerEndpoint::EVENT_TYPES.size > 1
  end

  test "an endpoint's url must be http(s) and its types known" do
    @endpoint.url = "ftp://till.example/orders"
    assert_not @endpoint.valid?
    @endpoint.url = "https://till.example/orders"
    @endpoint.event_types = ["order.teleported"]
    assert_not @endpoint.valid?
  end

  test "rotating the secret replaces it" do
    before = @endpoint.secret
    @endpoint.rotate_secret!
    assert_not_equal before, @endpoint.reload.secret
    assert @endpoint.secret.start_with?("whsec_")
  end

  test "pausing and resuming an endpoint" do
    @endpoint.pause!("partner asked for a break")
    assert_not @endpoint.reload.active?
    @endpoint.resume!
    assert @endpoint.reload.active?
  end
end
