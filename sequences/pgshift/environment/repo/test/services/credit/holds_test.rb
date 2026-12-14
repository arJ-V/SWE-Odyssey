require "test_helper"
require "support/credit_helpers"

module Credit
  class HoldsTest < ActiveSupport::TestCase
    include CreditHelpers

    test "placing a hold puts the customer on hold and says why" do
      c = customer
      hold = Holds.place!(c, reason: "overdue", by: "key:7", note: "three invoices over 60 days")
      assert_equal "on_hold", c.reload.status
      assert hold.current?
      assert_equal "key:7", hold.placed_by
    end

    test "a customer on hold keeps its hold" do
      c = customer
      first = Holds.place!(c, reason: "dispute", by: "key:7")
      again = Holds.place!(c.reload, reason: "overdue", by: "key:8")
      assert_equal first, again
      assert_equal "dispute", again.reason
      assert_equal 1, CreditHold.current.for_customer(c.id).count
    end

    test "a closed customer cannot be held" do
      c = customer
      c.update!(status: "closed")
      assert_raises(Holds::NotAllowed) { Holds.place!(c, reason: "manual", by: "key:7") }
    end

    test "lifting a hold makes the customer active and queues the invoices it held back" do
      c = customer
      hold = Holds.place!(c, reason: "over_limit", by: "key:7")
      held = make_order(status: "submitted")
      Holds.release!(hold, by: "key:9", note: "paid")
      assert_equal "active", c.reload.status
      assert_equal "key:9", hold.reload.released_by
      assert Job.where(job_class: "IssueInvoiceJob").where("arguments->>'order_id' = ?", held.id.to_s).exists?
      assert_raises(Holds::NotAllowed) { Holds.release!(hold, by: "key:9") }
    end

    test "the status change is in the audit trail with the actor" do
      c = customer
      Crateline::Actor.tag!("key:4242")
      Holds.place!(c, reason: "manual", by: Crateline::Current.actor)
      event = audit_events_for("customers", c.id).last
      assert_equal "update", event.action
      assert_equal "on_hold", event.changes_made["status"]
      assert_equal "key:4242", event.actor
    ensure
      Crateline::Actor.reset!
    end
  end
end
