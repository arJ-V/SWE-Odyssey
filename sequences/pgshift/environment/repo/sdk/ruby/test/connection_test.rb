class ConnectionTest < Minitest::Test
  def test_sends_the_key_and_json
    client = client_with({ "data" => { "id" => 1 } })
    client.post("/api/v1/orders", order: { reference: "PO-1" })
    req = last_request
    assert_equal :post, req.method
    assert_equal "Bearer ck_test", req.headers["Authorization"]
    assert_equal "application/json", req.headers["Content-Type"]
    assert_equal "application/json", req.headers["Accept"]
    assert_match(%r{\Acrateline_client-ruby/\d+\.\d+\.\d+\z}, req.headers["User-Agent"])
    assert_equal({ "order" => { "reference" => "PO-1" } }, req.json)
  end

  def test_answers_the_envelopes_data_and_meta
    client = client_with({ "data" => [{ "id" => 1 }], "meta" => { "page" => 2, "per" => 1 } })
    result = client.connection.get("/api/v1/orders")
    assert_equal [{ "id" => 1 }], result.data
    assert_equal({ "page" => 2, "per" => 1 }, result.meta)
    assert_equal 200, result.status
  end

  def test_get_has_no_body_or_content_type
    client = client_with({ "data" => {} })
    client.get("/api/v1/health")
    assert_nil last_request.body
    refute last_request.headers.key?("Content-Type")
  end

  def test_query_strings
    conn = client_with.connection
    assert_equal "/x", conn.with_query("/x", nil)
    assert_equal "/x?status=issued&overdue=true", conn.with_query("/x", { "status" => "issued", "overdue" => true, "q" => nil })
    assert_equal "/x?a=1&ids%5B%5D=1&ids%5B%5D=2", conn.with_query("/x?a=1", { ids: [1, 2] })
    assert_equal "/x?since=2026-10-01T00%3A00%3A00Z", conn.with_query("/x", { since: Time.utc(2026, 10, 1) })
  end

  def test_retries_502_503_504_then_succeeds
    client = client_with(FakeTransport.json(502, {}), FakeTransport.json(503, {}), { "data" => { "ok" => true } })
    assert_equal({ "ok" => true }, client.get("/api/v1/health"))
    assert_equal 3, requests.size
    assert_equal [0.2, 0.4], @slept.map { |s| s.round(2) }
  end

  def test_gives_up_after_the_retries
    client = client_with(*Array.new(4) { FakeTransport.json(504, { "raw" => "gateway" }) })
    error = assert_raises(CratelineClient::ServerError) { client.get("/api/v1/orders") }
    assert_equal 504, error.status
    assert_equal 4, requests.size
  end

  def test_retries_are_configurable
    client = client_with(FakeTransport.json(503, {}), FakeTransport.json(503, {}), retries: 1)
    assert_raises(CratelineClient::ServerError) { client.get("/api/v1/orders") }
    assert_equal 2, requests.size
  end

  def test_a_post_is_sent_again_on_502_as_in_1x
    client = client_with(FakeTransport.json(502, {}), { "data" => { "id" => 9 } })
    client.orders.create(reference: "PO-9")
    assert_equal 2, requests.size
    assert_equal requests[0].body, requests[1].body
  end

  def test_connection_errors_retry_and_reset_the_session
    client = client_with(Errno::ECONNREFUSED, Errno::ECONNRESET, { "data" => { "ok" => true } })
    assert_equal({ "ok" => true }, client.get("/api/v1/health"))
    assert_equal 2, @transport.resets
  end

  def test_connection_failed_after_the_retries
    client = client_with(*Array.new(4) { Net::OpenTimeout })
    error = assert_raises(CratelineClient::ConnectionFailed) { client.get("/api/v1/health") }
    assert_equal 4, error.attempts
    assert_match(/GET \/api\/v1\/health: Net::OpenTimeout/, error.message)
  end

  def test_other_errors_raise_at_once
    client = client_with(FakeTransport.error(409, "conflict", "order 4 is not a draft"))
    error = assert_raises(CratelineClient::Conflict) { client.patch("/api/v1/orders/4", order: { reference: "x" }) }
    assert_equal 1, requests.size
    assert_equal "conflict", error.code
    assert_equal "HTTP 409: conflict (order 4 is not a draft)", error.message
  end

  def test_logger
    lines = []
    logger = Object.new
    logger.define_singleton_method(:info) { |line| lines << line }
    client = client_with(FakeTransport.json(503, {}), { "data" => {} }, logger: logger)
    client.get("/api/v1/health")
    assert_equal ["crateline_client GET /api/v1/health -> 503", "crateline_client GET /api/v1/health -> 200 (attempt 2)"], lines
  end

  def test_a_body_that_is_not_json
    raw = CratelineClient::RawResponse.new(500, { "content-type" => ["text/html"] }, "<h1>oops</h1>")
    client = client_with(raw)
    error = assert_raises(CratelineClient::ServerError) { client.get("/api/v1/health") }
    assert_equal({ "raw" => "<h1>oops</h1>" }, error.body)
    assert_match(/HTTP 500: <h1>oops/, error.message)
  end

  def test_an_empty_success
    client = client_with(CratelineClient::RawResponse.new(204, {}, ""))
    assert_nil client.delete("/api/v1/orders/1/lines/2")
  end

  def test_request_id_on_errors
    client = client_with(FakeTransport.json(404, { "error" => { "code" => "not_found", "message" => "not found" } }, "X-Request-Id" => "req-77"))
    error = assert_raises(CratelineClient::NotFound) { client.orders.find(5) }
    assert_equal "req-77", error.request_id
  end
end
