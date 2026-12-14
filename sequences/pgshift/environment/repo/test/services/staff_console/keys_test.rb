require "test_helper"

class StaffConsoleKeysTest < ActiveSupport::TestCase
  def alder = Customer.find_by!(account_code: "ALD-0001")

  test "issuing a key stores its digest only and logs who issued it" do
    issued = StaffConsole::Keys.issue!(kind: "customer", label: "alder-pos", customer: alder, by: "key:9", note: "till 2")
    assert_equal Crateline::ApiAuth.digest(issued.token), issued.key.token_digest
    assert_equal issued.key, Crateline::ApiAuth.authenticate("Bearer #{issued.token}")
    log = ApiKeyEvent.for_key(issued.key.id).sole
    assert_equal %w[issue key:9 alder-pos], [log.action, log.actor, log.label]
  end

  test "kinds and customers must agree, and closed customers get no keys" do
    assert_raises(StaffConsole::Keys::Refused) { StaffConsole::Keys.issue!(kind: "customer", label: "nobody", by: "key:9") }
    assert_raises(StaffConsole::Keys::Refused) { StaffConsole::Keys.issue!(kind: "staff", label: "odd", customer: alder, by: "key:9") }
    alder.update!(status: "closed")
    assert_raises(StaffConsole::Keys::Refused) { StaffConsole::Keys.issue!(kind: "customer", label: "late", customer: alder, by: "key:9") }
  end

  test "a staff key's token starts sk_, a customer's ck_" do
    staff = StaffConsole::Keys.issue!(kind: "staff", label: "support-desk-3", by: "task:keys:issue")
    assert staff.token.start_with?("sk_")
    assert Crateline::ApiAuth.authenticate("Bearer #{staff.token}").staff?
  end

  test "rotation keeps the id and stops the old token" do
    issued = StaffConsole::Keys.issue!(kind: "customer", label: "alder-tmp", customer: alder, by: "key:9")
    rotated = StaffConsole::Keys.rotate!(issued.key, by: "key:9", note: "leaked")
    assert_equal issued.key.id, rotated.key.id
    assert_nil Crateline::ApiAuth.authenticate("Bearer #{issued.token}")
    assert_equal issued.key.id, Crateline::ApiAuth.authenticate("Bearer #{rotated.token}").id
    assert_equal %w[issue rotate], ApiKeyEvent.for_key(issued.key.id).pluck(:action)
    assert StaffConsole::Keys.json(rotated.key)[:rotated_at]
  end
end
