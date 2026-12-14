require "test_helper"
require "support/partner_helpers"

class PartnerEventsMaintenanceTest < ActiveSupport::TestCase
  include PartnerHelpers

  test "pruning deletes delivered events past retention and old attempts, never pending or dead ones" do
    e = endpoint!
    old, fresh, dead = Array.new(3) { OrderEvent.for_order(make_order.id).first }
    old.update!(state: "delivered", delivered_at: 100.days.ago)
    fresh.update!(state: "delivered", delivered_at: 1.day.ago)
    dead.update!(state: "dead", updated_at: 200.days.ago)
    PartnerDelivery.create!(order_event: old, partner_endpoint: e, attempt: 1, response_status: 200, duration_ms: 40, runner: "t", attempted_at: 100.days.ago)
    PartnerDelivery.create!(order_event: fresh, partner_endpoint: e, attempt: 1, response_status: 200, duration_ms: 40, runner: "t", attempted_at: 1.day.ago)
    result = PartnerEvents::Pruner.call
    assert_equal 1, result[:events]
    assert_equal 1, result[:deliveries]
    assert_equal [fresh.id, dead.id].sort, OrderEvent.where(id: [old.id, fresh.id, dead.id]).pluck(:id).sort
  end

  test "stats per endpoint: attempts, success, latency and what is pending" do
    e = endpoint!
    event = OrderEvent.for_order(make_order.id).first
    [[200, 40], [200, 60], [503, 900]].each_with_index do |(status, ms), i|
      PartnerDelivery.create!(order_event: event, partner_endpoint: e, attempt: i + 1, response_status: status, duration_ms: ms,
                              runner: "t", attempted_at: 1.hour.ago)
    end
    row = PartnerEvents::Stats.new(since: 1.day.ago).rows.find { |r| r.partner_endpoint_id == e.id }
    assert_equal [3, 2, 66.7, 50, 1], [row.attempts, row.succeeded, row.success_rate, row.p50_ms, row.pending]
  end

  test "the reconcile job records missed events and gives back lapsed claims" do
    endpoint!
    order = submit!(make_order)
    Orders::BulkCancel.call(ids: [order.id])
    OrderEvent.for_order(order.id).first.update!(claimed_by: "gone:1", claimed_until: 1.minute.ago)
    assert_equal 1, PartnerEventsReconcileJob.new.run(hours: 1)
    assert_nil OrderEvent.for_order(order.id).first.claimed_by
  end
end
