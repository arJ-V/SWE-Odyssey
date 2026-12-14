require "test_helper"
require "support/credit_helpers"

class CreditHoldTest < ActiveSupport::TestCase
  include CreditHelpers

  test "a hold needs a known reason and who placed it" do
    hold = CreditHold.new(customer: customer, reason: "bad vibes", placed_at: Time.current)
    assert_not hold.valid?
    assert hold.errors[:reason].any?
    assert hold.errors[:placed_by].any?
  end

  test "a review date comes after the hold" do
    hold = CreditHold.new(customer: customer, reason: "manual", placed_at: Time.current, placed_by: "key:1", review_on: Date.current - 1)
    assert_not hold.valid?
    assert_includes hold.errors[:review_on], "must be after the hold is placed"
  end

  test "a lifted hold names who lifted it" do
    hold = CreditHold.new(customer: customer, reason: "manual", placed_at: 2.days.ago, placed_by: "key:1", released_at: Time.current)
    assert_not hold.valid?
    assert hold.errors[:released_by].any?
  end

  test "current holds and holds due for review" do
    c = customer
    open = CreditHold.create!(customer: c, reason: "dispute", placed_at: 10.days.ago, placed_by: "key:1", review_on: Date.current)
    CreditHold.create!(customer: c, reason: "manual", placed_at: 40.days.ago, placed_by: "key:1",
                       released_at: 20.days.ago, released_by: "key:1")
    assert_equal [open], CreditHold.current.for_customer(c.id).to_a
    assert_includes CreditHold.due_for_review(Date.current), open
    assert_equal 10, open.days_on_hold
  end

  test "one open hold per customer" do
    c = customer
    CreditHold.create!(customer: c, reason: "manual", placed_at: Time.current, placed_by: "key:1")
    assert_raises(ActiveRecord::RecordNotUnique) do
      CreditHold.create!(customer: c, reason: "overdue", placed_at: Time.current, placed_by: "key:1")
    end
  end
end
