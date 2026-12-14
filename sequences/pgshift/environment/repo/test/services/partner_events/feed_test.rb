require "test_helper"
require "support/partner_helpers"
require Rails.root.join("tools/partner-mock/server").to_s

# The feed against the mock partner (tools/partner-mock): claims, signed delivery, order per endpoint.
class PartnerEventsFeedTest < ActiveSupport::TestCase
  include PartnerHelpers

  setup do
    @endpoint = endpoint!
    @partner = PartnerMock::Server.new(port: 0, secret: @endpoint.secret).start
    @endpoint.update!(url: "http://127.0.0.1:#{@partner.port}/hooks/crateline")
  end

  teardown { @partner.stop }

  test "the feed delivers each endpoint's events in order to a partner that checks the signature" do
    order = submit!(make_order(lines: 2))
    order.update!(status: "shipped")
    feed = PartnerEvents::Feed.new(runner: "test:feed", logger: Logger.new(nil))
    assert_equal 3, feed.drain
    assert_equal %w[order.created order.submitted order.shipped], @partner.accepted.map { |e| e[:type] }
    assert_empty @partner.refused
    assert_equal %w[delivered], OrderEvent.for_order(order.id).pluck(:state).uniq
  end

  test "only each endpoint's oldest pending event is claimed, and only when due" do
    order = submit!(make_order)
    first, second = OrderEvent.for_order(order.id).to_a
    first.update!(next_attempt_at: 1.hour.from_now)
    assert_empty PartnerEvents::Claims.claim(runner: "test:a")
    first.update!(next_attempt_at: 1.minute.ago)
    assert_equal [first.id], PartnerEvents::Claims.claim(runner: "test:a").map(&:id)
    assert_empty PartnerEvents::Claims.claim(runner: "test:b"), "claimed by another feed"
    PartnerEvents::Claims.release(runner: "test:a")
    first.update!(state: "delivered")
    assert_equal [second.id], PartnerEvents::Claims.claim(runner: "test:b").map(&:id)
  end

  test "a paused endpoint's events wait" do
    make_order
    @endpoint.pause!("partner asked")
    assert_empty PartnerEvents::Claims.claim(runner: "test:a")
  end

  test "a wrong secret is refused by the partner and retried" do
    make_order
    @endpoint.rotate_secret!
    PartnerEvents::Feed.new(runner: "test:feed", logger: Logger.new(nil)).drain
    assert_equal ["signature does not match"], @partner.refused.map { |r| r[:reason] }
    assert_equal "HTTP 401", OrderEvent.last.last_error
  end
  test "a ping reaches the partner signed with the current secret" do
    result = PartnerEvents::Ping.call(@endpoint)
    assert result.ok?, result.error
    assert_equal 204, result.status
    assert_equal ["ping"], @partner.accepted.map { |e| e[:type] }
    @endpoint.update!(secret: PartnerEndpoint.new_secret)
    refute PartnerEvents::Ping.call(@endpoint).ok?
  end

  test "a backfill sends the customer's orders as they are now, after what is pending" do
    shipped = submit!(make_order)
    shipped.update!(status: "shipped")
    old = submit!(make_order)
    old.update_columns(updated_at: 40.days.ago)
    make_order # a draft: left out
    events = PartnerEvents::Backfill.call(@endpoint, since: 30.days.ago)
    assert_equal [["order.shipped", shipped.id]], events.map { |e| [e.event_type, e.order_id] }
    PartnerEvents::Feed.new(runner: "test:feed", logger: Logger.new(nil)).drain
    types = @partner.accepted.map { |e| e[:type] }
    assert_equal "order.shipped", types.last
    @endpoint.pause!("partner asked")
    assert_raises(PartnerEvents::Backfill::Refused) { PartnerEvents::Backfill.call(@endpoint, since: 30.days.ago) }
  end
  test "the health check reports the backlog and endpoints failing for an hour" do
    make_order
    @endpoint.update!(failing_since: 2.hours.ago)
    report = PartnerEvents::Feed.new(runner: "test:feed", logger: Logger.new(nil)).check
    refute report[:ok]
    assert(report[:lines].any? { |l| l.include?("oldest pending event") })
    assert(report[:lines].any? { |l| l.include?("failing since") })
  end
end
