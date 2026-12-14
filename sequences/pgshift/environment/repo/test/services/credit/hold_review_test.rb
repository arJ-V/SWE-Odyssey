require "test_helper"
require "support/credit_helpers"

module Credit
  class HoldReviewTest < ActiveSupport::TestCase
    include CreditHelpers

    test "an over-limit hold lifts itself once the customer is back within its limit" do
      c = customer
      hold = Holds.place!(c, reason: "over_limit", by: "key:7")
      balance!(c, outstanding: c.credit_limit_cents + 10_000)
      assert_empty HoldReview.call(by: "job:CreditHoldsJob").lifted
      balance!(c, outstanding: c.credit_limit_cents - 10_000)
      assert_equal [hold], HoldReview.call(by: "job:CreditHoldsJob").lifted
      assert_equal "active", c.reload.status
    end

    test "other holds wait for a person" do
      c = customer
      Holds.place!(c, reason: "dispute", by: "key:7", review_on: Date.current)
      balance!(c, outstanding: 0)
      result = HoldReview.call(by: "job:CreditHoldsJob")
      assert_empty result.lifted
      assert_includes result.due_for_review.map(&:customer_id), c.id
    end

    test "long overdue or over the limit makes a candidate" do
      c = customer
      balance!(c, outstanding: c.credit_limit_cents, overdue: c.credit_limit_cents, oldest_due_on: Date.current - 90)
      over = customer("BRA-0002")
      balance!(over, outstanding: over.credit_limit_cents * 2)
      fine = customer("COR-0003")
      balance!(fine, outstanding: 1_000, overdue: 1_000, oldest_due_on: Date.current - 3)
      candidates = HoldReview.new(today: Date.current).candidates.index_by(&:account_code)
      assert_match(/overdue since/, candidates.fetch("ALD-0001").why.join)
      assert_equal ["over the limit"], candidates.fetch("BRA-0002").why
      assert_not candidates.key?("COR-0003")
    end
  end
end
