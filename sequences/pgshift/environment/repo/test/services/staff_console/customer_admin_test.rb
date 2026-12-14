require "test_helper"
require "support/credit_helpers"
require "support/partner_helpers"

class StaffConsoleCustomerAdminTest < ActiveSupport::TestCase
  include CreditHelpers
  include PartnerHelpers

  test "account codes come from the name's letters and do not collide" do
    code = StaffConsole::CustomerAdmin.next_account_code("Alder & Co Wholefoods")
    assert_match(/\AALD-\d{4}\z/, code)
    refute Customer.exists?(account_code: code)
    assert_match(/\AXYX-/, StaffConsole::CustomerAdmin.next_account_code("Xy"))
    assert_raises(StaffConsole::CustomerAdmin::Refused) { StaffConsole::CustomerAdmin.next_account_code("1234") }
  end

  test "closing pauses the partner endpoint and logs each key revoked" do
    c = customer("COR-0003")
    e = endpoint!("COR-0003")
    StaffConsole::CustomerAdmin.close!(c, by: "key:9", reason: "moved to a competitor")
    refute e.reload.active
    assert_equal "account closed", e.paused_reason
    assert_equal %w[revoke], ApiKeyEvent.for_customer(c.id).pluck(:action).uniq
    assert_raises(StaffConsole::CustomerAdmin::Refused) { StaffConsole::CustomerAdmin.close!(c, by: "key:9", reason: "again") }
  end

  test "the activity of an account lists its changes, orders, keys and holds, newest first" do
    c = customer("BRA-0002")
    Crateline::Actor.tag!("key:9")
    submit!(make_order(account_code: "BRA-0002"))
    StaffConsole::Keys.issue!(kind: "customer", label: "bramble-till", customer: c, by: "key:9")
    Credit::Holds.place!(c, reason: "manual", by: "key:9")
    kinds = StaffConsole::Activity.new(c).entries.map { |e| e[:kind] }
    assert_includes kinds, "order"
    assert_includes kinds, "key"
    assert_includes kinds, "hold"
    times = StaffConsole::Activity.new(c).entries.map { |e| e[:at] }
    assert_equal times.sort.reverse, times
  ensure
    Crateline::Actor.reset!
  end
end
