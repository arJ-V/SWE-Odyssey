require "test_helper"
require "support/partner_helpers"

class PartnerEventsJobsTest < ActiveSupport::TestCase
  include PartnerHelpers

  test "the reconcile and prune jobs run through the worker" do
    endpoint!
    order = submit!(make_order)
    Orders::BulkCancel.call(ids: [order.id])
    PartnerEventsReconcileJob.enqueue(run_at: 1.minute.ago, hours: 1)
    PartnerEventsPruneJob.enqueue(run_at: 1.minute.ago)
    runner = Crateline::JobRunner.new(threads: 1)
    2.times { assert runner.work_one }
    assert_equal %w[done done], Job.where(job_class: %w[PartnerEventsReconcileJob PartnerEventsPruneJob]).pluck(:status)
    assert_equal "order.cancelled", OrderEvent.for_order(order.id).last.event_type
  end
end
