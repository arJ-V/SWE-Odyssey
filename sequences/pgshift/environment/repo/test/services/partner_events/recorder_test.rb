require "test_helper"
require "support/partner_helpers"

class PartnerEventsRecorderTest < ActiveSupport::TestCase
  include PartnerHelpers

  test "an order of a customer with an endpoint records its changes in the outbox" do
    endpoint = endpoint!
    order = make_order(lines: 2)
    submit!(order)
    order.update!(status: "picking")
    events = OrderEvent.for_order(order.id).to_a
    assert_equal %w[order.created order.submitted order.picking], events.map(&:event_type)
    assert(events.all? { |e| e.partner_endpoint_id == endpoint.id && e.state == "pending" })
    submitted = events[1].payload["order"]
    assert_equal "submitted", submitted["status"]
    assert_equal order.total_cents, submitted["total_cents"]
    assert_equal 2, submitted["lines"].size
    assert_equal "ALD-0001", submitted.dig("customer", "account_code")
    assert_equal order.customer.name, submitted.dig("customer", "name")
  end

  test "a draft's own edits make no event; a submitted order's do" do
    endpoint!
    order = make_order
    count = OrderEvent.count
    order.update!(reference: "PO-T-renamed")
    assert_equal count, OrderEvent.count
    submit!(order)
    order.update!(reference: "PO-T-renamed-again")
    assert_equal "order.updated", OrderEvent.for_order(order.id).last.event_type
  end

  test "customers without an active endpoint, or one that does not take the type, record nothing" do
    order = make_order(account_code: "BRA-0002")
    submit!(order)
    assert_empty OrderEvent.for_order(order.id)
    endpoint!("COR-0003", active: false)
    assert_empty OrderEvent.for_order(submit!(make_order(account_code: "COR-0003")).id)
    endpoint!("DUN-0004", event_types: %w[order.shipped])
    order = submit!(make_order(account_code: "DUN-0004"))
    assert_empty OrderEvent.for_order(order.id)
    order.update!(status: "shipped")
    assert_equal ["order.shipped"], OrderEvent.for_order(order.id).map(&:event_type)
  end

  test "the envelope names the event and carries the payload" do
    endpoint!
    event = OrderEvent.for_order(make_order.id).first
    envelope = event.envelope
    assert_equal "evt_#{event.id}", envelope[:id]
    assert_equal "order.created", envelope[:type]
    assert_equal PartnerEvents::Payload::VERSION, envelope[:data]["version"]
  end

  test "reconcile records what a write outside callbacks changed, once" do
    endpoint!
    order = submit!(make_order)
    Orders::BulkCancel.call(ids: [order.id])
    recorded = PartnerEvents::Reconcile.call(since: 1.hour.ago)
    assert_equal ["order.cancelled"], recorded.map(&:event_type)
    assert_equal "cancelled", recorded.first.payload.dig("order", "status")
    assert_empty PartnerEvents::Reconcile.call(since: 1.hour.ago)
  end
end
