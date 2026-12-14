# The jar keeps what the API sets and sends it back, as a browser would.
class CookieJarTest < Minitest::Test
  def setup
    @now = Time.utc(2026, 10, 5, 12, 0, 0)
    @jar = CratelineClient::CookieJar.new(clock: -> { @now })
  end

  def test_keeps_and_sends_back
    @jar.store(["lb=web-2; Path=/; HttpOnly", "region=north"])
    assert_equal "lb=web-2; region=north", @jar.header_for("/api/v1/orders")
    assert_equal "web-2", @jar["lb"]
  end

  def test_replaces_a_cookie_set_again
    @jar.store(["lb=web-1"])
    @jar.store(["lb=web-2"])
    assert_equal 1, @jar.size
    assert_equal "lb=web-2", @jar.header_for("/")
  end

  def test_max_age_and_expires
    @jar.store(["short=1; Max-Age=60", "dated=1; Expires=Mon, 05 Oct 2026 12:30:00 GMT"])
    assert_equal 2, @jar.header_for("/").split("; ").size
    @now += 120
    assert_equal "dated=1", @jar.header_for("/")
    @now += 3600
    assert_nil @jar.header_for("/")
  end

  def test_max_age_wins_over_expires
    @jar.store(["both=1; Expires=Mon, 05 Oct 2026 11:00:00 GMT; Max-Age=600"])
    assert_equal "both=1", @jar.header_for("/")
  end

  def test_max_age_zero_removes
    @jar.store(["lb=web-1"])
    @jar.store(["lb=; Max-Age=0"])
    assert @jar.empty?
  end

  def test_paths
    @jar.store(["scoped=1; Path=/api/v1/orders", "root=1"])
    assert_equal "scoped=1; root=1", @jar.header_for("/api/v1/orders/4?x=1")
    assert_equal "root=1", @jar.header_for("/api/v1/ordersx")
    assert_equal "root=1", @jar.header_for("/api/v1/invoices")
  end

  def test_secure_cookies_only_over_https
    @jar.store(["s=1; Secure"])
    assert_nil @jar.header_for("/", secure: false)
    assert_equal "s=1", @jar.header_for("/", secure: true)
  end

  def test_ignores_junk
    @jar.store(["", "=novalue", "; Path=/"])
    assert @jar.empty?
  end

  def test_the_client_sends_what_the_api_set
    set = FakeTransport.json(200, { "data" => {} }, "Set-Cookie" => ["lb=web-2; Path=/"])
    client = client_with(set, { "data" => {} })
    client.get("/api/v1/health")
    client.get("/api/v1/orders")
    assert_nil requests[0].headers["Cookie"]
    assert_equal "lb=web-2", requests[1].headers["Cookie"]
    assert_equal({ "lb" => "web-2" }, client.connection.cookies.to_h)
  end

  def test_cookies_from_a_retried_answer_are_kept
    first = FakeTransport.json(503, {}, "Set-Cookie" => ["lb=web-1"])
    client = client_with(first, { "data" => {} })
    client.get("/api/v1/orders")
    assert_equal "lb=web-1", requests[1].headers["Cookie"]
  end
end
