require "test_helper"
require "support/partner_helpers"

class PartnerEventsDeliveryTest < ActiveSupport::TestCase
  include PartnerHelpers

  setup do
    @endpoint = endpoint!
    @event = OrderEvent.for_order(make_order.id).first
  end

  test "a 2xx delivers the event, signed with the endpoint's secret" do
    partner = StubPartner.new(204)
    result = PartnerEvents::Delivery.call(@event, runner: "test:1", http: partner)
    assert_equal :delivered, result.outcome
    call = partner.calls.first
    assert_equal @endpoint.url, call[:url]
    assert PartnerEvents::Signature.verify!(@endpoint.secret, call[:body], call[:headers]["X-Crateline-Signature"])
    assert_equal "order.created", call[:headers]["X-Crateline-Event"]
    assert_equal "#{@event.public_id}-1", call[:headers]["X-Crateline-Delivery"]
    @event.reload
    assert_equal ["delivered", 1], [@event.state, @event.attempts]
    assert_equal [204], @event.partner_deliveries.pluck(:response_status)
  end

  test "a failure is tried again later and marks the endpoint failing" do
    result = PartnerEvents::Delivery.call(@event, runner: "test:1", http: StubPartner.new(503))
    assert_equal :retry, result.outcome
    @event.reload
    assert_equal "pending", @event.state
    assert_operator @event.next_attempt_at, :>, 25.seconds.from_now
    assert_equal "HTTP 503", @event.last_error
    assert @endpoint.reload.failing_since
    PartnerEvents::Delivery.call(@event.reload, runner: "test:1", http: StubPartner.new(200))
    assert_nil @endpoint.reload.failing_since
  end

  test "a partner that does not answer is a failure with the error" do
    result = PartnerEvents::Delivery.call(@event, runner: "test:1", http: StubPartner.new(Net::OpenTimeout.new("execution expired")))
    assert_equal :retry, result.outcome
    assert_match(/Net::OpenTimeout/, @event.reload.last_error)
    assert_nil @event.partner_deliveries.first.response_status
  end

  test "410 Gone gives the event up and pauses the endpoint" do
    assert_equal :paused, PartnerEvents::Delivery.call(@event, runner: "test:1", http: StubPartner.new(410)).outcome
    assert_equal "dead", @event.reload.state
    refute @endpoint.reload.active
  end

  test "the last attempt gives the event up; staff can send it again" do
    @event.update!(attempts: OrderEvent::MAX_ATTEMPTS - 1)
    assert_equal :dead, PartnerEvents::Delivery.call(@event, runner: "test:1", http: StubPartner.new(500)).outcome
    PartnerEvents::Redeliver.event!(@event.reload)
    assert_equal ["pending", 0], [@event.state, @event.attempts]
    assert_raises(PartnerEvents::Redeliver::Refused) { PartnerEvents::Redeliver.event!(@event) }
  end

  test "the backoff grows and stays under the hour with its jitter" do
    delays = (1..7).map { |n| PartnerEvents::Backoff.delay(n, rnd: Random.new(1)) }
    assert_equal delays, delays.sort
    assert_operator delays.last, :<=, 3960
    assert PartnerEvents::Backoff.exhausted?(OrderEvent::MAX_ATTEMPTS)
  end
end
