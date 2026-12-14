require "test_helper"

class ApiKeyEventTest < ActiveSupport::TestCase
  test "a log row is only ever added" do
    e = ApiKeyEvent.create!(api_key_id: 1, label: "ops-dev", kind: "staff", action: "rotate", actor: "key:1", created_at: Time.current)
    assert_raises(ActiveRecord::ReadOnlyRecord) { e.update!(note: "changed") }
    refute ApiKeyEvent.new(api_key_id: 1, label: "x", kind: "staff", action: "lend", actor: "key:1").valid?
  end
end
