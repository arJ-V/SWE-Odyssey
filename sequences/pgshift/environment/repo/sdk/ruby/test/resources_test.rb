class ResourcesTest < Minitest::Test
  def customer_json(id: 3)
    { "id" => id, "account_code" => "COR-0003", "name" => "Corvid Grocers", "legal_name" => "Corvid Grocers Ltd",
      "email" => "orders@corvid.example", "region" => "east", "status" => "active", "credit_limit_cents" => 250_000 }
  end

  def test_customers
    client = client_with({ "data" => [customer_json], "meta" => { "page" => 1, "per" => 1 } },
                         { "data" => customer_json.merge("outstanding_cents" => 1200) })
    me = client.customers.me
    assert_equal ["/api/v1/customers?page=1&per=1", "/api/v1/customers/3"], requests.map(&:path)
    assert_equal 1200, me.outstanding_cents
  end

  def test_me_without_a_customer
    client = client_with({ "data" => [], "meta" => { "page" => 1, "per" => 1 } })
    assert_raises(CratelineClient::NotFound) { client.customers.me }
  end

  def test_customer_update_checks_fields
    client = client_with({ "data" => customer_json })
    client.customers.update(3, email: "new@corvid.example", status: "on_hold")
    assert_equal({ "customer" => { "email" => "new@corvid.example", "status" => "on_hold" } }, last_request.json)
    assert_raises(ArgumentError) { client.customers.update(3, account_code: "X") }
  end

  def test_customer_create
    client = client_with({ "data" => customer_json(id: 9) })
    c = client.customers.create(account_code: "EVE-0009", name: "Evergreen", legal_name: "Evergreen Ltd", email: "a@b.c", region: "west")
    assert_equal 9, c.id
    assert_equal "EVE-0009", last_request.json.dig("customer", "account_code")
  end

  def test_invoices_and_pdf
    pdf = CratelineClient::RawResponse.new(200, { "content-type" => ["application/pdf"] }, "%PDF-1.4\n\xE2\x9C\x93".b)
    client = client_with({ "data" => [], "meta" => { "page" => 1, "per" => 50 } }, pdf)
    client.invoices.list(overdue: true)
    assert_equal "/api/v1/invoices?overdue=true&page=1&per=50", requests[0].path
    bytes = client.invoices.pdf(2)
    assert_equal Encoding::BINARY, bytes.encoding
    assert bytes.start_with?("%PDF")
    assert_equal "application/pdf", requests[1].headers["Accept"]
  end

  def test_save_pdf
    pdf = CratelineClient::RawResponse.new(200, { "content-type" => ["application/pdf"] }, "%PDF-1.4")
    client = client_with(pdf)
    file = File.join(Dir.tmpdir, "crateline-client-test-#{Process.pid}.pdf")
    assert_equal file, client.invoices.save_pdf(2, file)
    assert_equal "%PDF-1.4", File.binread(file)
  ensure
    File.delete(file) if file && File.exist?(file)
  end

  def test_open_total
    issued = [{ "id" => 1, "status" => "issued", "total_cents" => 100 }, { "id" => 2, "status" => "issued", "total_cents" => 250 }]
    client = client_with({ "data" => issued, "meta" => { "page" => 1, "per" => 200 } })
    assert_equal 350, client.invoices.open_total_cents
    assert_equal "/api/v1/invoices?status=issued&page=1&per=200", last_request.path
  end

  def test_products_by_sku
    products = [{ "id" => 1, "sku" => "SKU-10012" }, { "id" => 2, "sku" => "SKU-10031" }]
    client = client_with({ "data" => products, "meta" => { "page" => 1, "per" => 200 } },
                         { "data" => products, "meta" => { "page" => 1, "per" => 200 } })
    assert_equal 2, client.products.by_sku("SKU-10031").id
    assert_equal %w[SKU-10012 SKU-10031], client.products.index_by_sku.keys
  end

  def test_audit_trail
    client = client_with({ "data" => [{ "id" => 1, "action" => "insert", "changed" => { "reference" => "PO-1" } }],
                           "meta" => { "page" => 1, "per" => 200 } })
    events = client.audit_events.for_order(41)
    assert_equal "/api/v1/audit_events?subject_table=orders&subject_id=41&page=1&per=200", last_request.path
    assert_equal ["reference"], events.first.changed_columns
    assert_raises(ArgumentError) { client.audit_events.trail("api_keys", 1) }
  end

  def test_staff_credit_and_flags
    client = client_with({ "data" => { "customer_id" => 3, "credit_limit_cents" => 100, "outstanding_cents" => 40,
                                       "available_cents" => 60, "overdue_cents" => 0 } },
                         { "data" => [{ "name" => "pdf_v2", "enabled" => false }, { "name" => "bulk_cancel", "enabled" => true }] },
                         { "data" => { "name" => "pdf_v2", "enabled" => true } })
    assert_equal 60, client.staff.credit(3).available_cents
    assert_equal "/api/v1/staff/customers/3/credit", requests[0].path
    assert client.staff.flag_on?(3, :bulk_cancel)
    flag = client.staff.set_flag(3, "pdf_v2", 1)
    assert flag.enabled?
    assert_equal [:put, "/api/v1/staff/customers/3/flags/pdf_v2", { "enabled" => true }], [last_request.method, last_request.path, last_request.json]
  end

  def test_staff_needs_a_staff_key
    client = client_with(FakeTransport.error(403, "forbidden", "a staff key is required"))
    assert_raises(CratelineClient::Forbidden) { client.staff.credit(3) }
  end

  def test_report
    client = client_with({ "data" => { "since" => "2026-07-07T00:00:00Z",
                                       "regions" => [{ "region" => "north", "orders" => 12, "revenue_cents" => 123_400,
                                                       "lines" => 30, "cases" => 88, "weeks" => [], "top_products" => [] }] } })
    since, regions = client.reports.orders_by_region(since: Time.utc(2026, 7, 7))
    assert_equal Time.utc(2026, 7, 7), since
    assert_equal "1,234.00", regions.first.revenue
    assert_equal "/api/v1/reports/orders_by_region?since=2026-07-07T00%3A00%3A00Z", last_request.path
  end

  def test_health_and_the_1x_interface
    client = client_with({ "data" => { "status" => "ok" } }, { "data" => { "id" => 1 } })
    assert_equal "ok", client.health["status"]
    assert_equal({ "id" => 1 }, client.get("/api/v1/orders/1"))
  end

  def test_path_segments_are_escaped
    client = client_with({ "data" => { "name" => "a/b", "enabled" => true } })
    client.staff.set_flag(3, "a/b", true)
    assert_equal "/api/v1/staff/customers/3/flags/a%2Fb", last_request.path
  end
end
