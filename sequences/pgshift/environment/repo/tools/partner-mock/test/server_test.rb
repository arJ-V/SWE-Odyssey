# The mock partner's own tests (no database, no bundle): ruby tools/partner-mock/test/server_test.rb
require "minitest/autorun"
require "net/http"
require_relative "../server"

class PartnerMockTest < Minitest::Test
  SECRET = "whsec_test_secret"

  def setup
    @server = PartnerMock::Server.new(port: 0, secret: SECRET).start
  end

  def teardown
    @server.stop
  end

  def post(body, t: Time.now.to_i, secret: SECRET, path: "/hooks/crateline")
    sig = "t=#{t},v1=#{OpenSSL::HMAC.hexdigest('SHA256', secret, "#{t}.#{body}")}"
    Net::HTTP.start("127.0.0.1", @server.port) do |h|
      h.post(path, body, "Content-Type" => "application/json", "X-Crateline-Signature" => sig, "X-Crateline-Delivery" => "evt_1-1")
    end
  end

  def event(id = "evt_1") = JSON.generate(id: id, type: "order.submitted", created_at: "2026-11-30T10:00:00.000Z", data: { order: { id: 1 } })

  def test_accepts_a_signed_event_once
    assert_equal "204", post(event).code
    assert_equal "204", post(event).code
    assert_equal ["evt_1"], @server.accepted.map { |e| e[:id] }
  end

  def test_refuses_a_wrong_secret_and_a_stale_timestamp
    assert_equal "401", post(event, secret: "whsec_other").code
    assert_equal "401", post(event, t: Time.now.to_i - 3600).code
    assert_empty @server.accepted
    assert_equal ["signature does not match", "stale timestamp"], @server.refused.map { |r| r[:reason] }
  end

  def test_refuses_what_is_not_an_event
    assert_equal "400", post("{}").code
    assert_equal "400", post("not json").code
  end

  def test_lists_what_it_accepted
    post(event("evt_7"))
    body = Net::HTTP.get(URI("http://127.0.0.1:#{@server.port}/events"))
    assert_equal ["evt_7"], JSON.parse(body).map { |e| e["id"] }
  end

  def test_can_be_told_to_fail_and_to_be_gone
    failing = PartnerMock::Server.new(port: 0, secret: SECRET, fail_every: 2, fail_status: 503).start
    gone = PartnerMock::Server.new(port: 0, secret: SECRET, gone: true).start
    sig = ->(b) { t = Time.now.to_i; "t=#{t},v1=#{OpenSSL::HMAC.hexdigest('SHA256', SECRET, "#{t}.#{b}")}" }
    codes = 2.times.map do |i|
      body = event("evt_#{i}")
      Net::HTTP.start("127.0.0.1", failing.port) { |h| h.post("/", body, "X-Crateline-Signature" => sig.call(body)).code }
    end
    assert_equal %w[204 503], codes
    assert_equal "410", Net::HTTP.start("127.0.0.1", gone.port) { |h| h.post("/", event, "X-Crateline-Signature" => sig.call(event)).code }
  ensure
    failing&.stop
    gone&.stop
  end
end
