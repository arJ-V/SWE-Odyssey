require "test_helper"
require_relative "../../support/factories"
require_relative "../../support/partner_helpers"

module PartnerEvents
  # The staff side of an endpoint's life: registering, health, test pings, sending events again and
  # removing it.
  class EndpointsTest < ActiveSupport::TestCase
    include Factories
    include PartnerHelpers

    setup do
      @customer = factory_customer
      @product = factory_product
    end

    def register(customer = @customer, **options)
      Endpoints.register!(customer, url: "https://pos.example/hooks", by: "key:1", **options)
    end

    # The events an order of the customer makes as it is placed and submitted.
    def events_for(endpoint)
      submit!(factory_order(@customer, lines: [[@product, 1]]))
      OrderEvent.where(partner_endpoint_id: endpoint.id).order(:id).to_a
    end

    test "an endpoint is registered once per customer with a fresh secret" do
      endpoint = register(event_types: ["order.submitted"])
      assert endpoint.active?
      assert_match(/\Awhsec_\h{48}\z/, endpoint.secret)
      assert_equal ["order.submitted"], endpoint.event_types
      assert_equal "key:1", endpoint.created_by
      error = assert_raises(Endpoints::Refused) { register }
      assert_match(/already has an endpoint/, error.message)
    end

    test "a closed customer gets no endpoint" do
      @customer.update!(status: "closed")
      assert_raises(Endpoints::Refused) { register }
    end

    test "removing an endpoint gives up its pending events and pauses it" do
      endpoint = register
      events = events_for(endpoint)
      assert_not_empty events
      Endpoints.remove!(endpoint)
      endpoint.reload
      assert_not endpoint.active?
      assert_equal "removed by staff", endpoint.paused_reason
      events.each do |e|
        e.reload
        assert_equal "dead", e.state
        assert_equal "endpoint removed", e.last_error
      end
    end

    test "health counts what is pending and what died" do
      endpoint = register
      events = events_for(endpoint)
      events.first.update!(state: "dead")
      health = Endpoints.health(endpoint)
      assert_equal events.size - 1, health[:pending]
      assert_equal 1, health[:dead]
      assert_equal 0, health[:failures_24h]
      assert_nil health[:last_success_at]
    end

    test "a dead event is sent again from scratch; a pending one is refused" do
      endpoint = register
      event = events_for(endpoint).first
      assert_raises(Redeliver::Refused) { Redeliver.event!(event) }

      event.update!(state: "dead", attempts: OrderEvent::MAX_ATTEMPTS, last_error: "HTTP 500")
      Redeliver.event!(event)
      event.reload
      assert_equal ["pending", 0, nil], [event.state, event.attempts, event.last_error]
    end

    test "nothing is sent again to a paused endpoint" do
      endpoint = register
      event = events_for(endpoint).first
      event.update!(state: "dead")
      endpoint.update!(active: false)
      assert_raises(Redeliver::Refused) { Redeliver.event!(event.reload) }
      assert_raises(Redeliver::Refused) { Redeliver.range!(endpoint.reload, 1.day.ago..) }
    end

    test "a range sends dead events again, and delivered ones only when asked" do
      endpoint = register
      events_for(endpoint)
      dead, delivered = events_for(endpoint).first(2)
      dead.update!(state: "dead")
      delivered.update!(state: "delivered", delivered_at: Time.current)
      assert_equal 1, Redeliver.range!(endpoint, 1.hour.ago..)
      assert_equal "pending", dead.reload.state
      assert_equal "delivered", delivered.reload.state

      assert_equal 1, Redeliver.range!(endpoint, 1.hour.ago.., delivered: true)
      assert_equal "pending", delivered.reload.state
    end

    test "a ping reports the partner's answer" do
      endpoint = register
      ok = Ping.call(endpoint, http: StubPartner.new(204))
      assert ok.ok?
      assert_equal 204, ok.status

      refused = Ping.call(endpoint, http: StubPartner.new(401))
      assert_equal "HTTP 401", refused.error
      down = Ping.call(endpoint, http: StubPartner.new(Errno::ECONNREFUSED.new("pos.example")))
      assert_nil down.status
      assert_match(/ECONNREFUSED|Connection refused/, down.error)
      assert_equal false, down.as_json[:ok]
    end

    test "attempts run out at the event's maximum" do
      assert_not Backoff.exhausted?(OrderEvent::MAX_ATTEMPTS - 1)
      assert Backoff.exhausted?(OrderEvent::MAX_ATTEMPTS)
      assert_equal 30, Backoff.delay(1, rnd: Random.new(1).tap { |r| def r.rand = 0.0 })
      assert_equal 3_600, Backoff.delay(9, rnd: Random.new(1).tap { |r| def r.rand = 0.0 })
    end
  end
end
