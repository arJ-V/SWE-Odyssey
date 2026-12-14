class OrdersTest < Minitest::Test
  def test_list_with_filters
    client = client_with({ "data" => [order_json], "meta" => { "page" => 1, "per" => 50 } })
    page = client.orders.list(status: "submitted", placed_after: Time.utc(2026, 10, 1))
    assert_equal "/api/v1/orders?status=submitted&placed_after=2026-10-01T00%3A00%3A00Z&page=1&per=50", last_request.path
    assert_equal [41], page.map(&:id)
    assert page.last?
  end

  def test_unknown_filters_raise_before_sending
    client = client_with
    assert_raises(ArgumentError) { client.orders.list(colour: "red") }
    assert_empty requests
  end

  def test_find_and_by_reference
    client = client_with({ "data" => [order_json(id: 5)], "meta" => { "page" => 1, "per" => 1 } },
                         { "data" => order_json(id: 5, lines: [line_json]) })
    order = client.orders.find_by_reference("PO-5")
    assert_equal "/api/v1/orders?reference=PO-5&page=1&per=1", requests[0].path
    assert_equal "/api/v1/orders/5", requests[1].path
    assert_equal 1, order.lines.size
  end

  def test_by_reference_none
    client = client_with({ "data" => [], "meta" => { "page" => 1, "per" => 1 } })
    assert_nil client.orders.find_by_reference("PO-404")
  end

  def test_create_for_a_customer_and_as_staff
    client = client_with({ "data" => order_json }, { "data" => order_json })
    client.orders.create(reference: "PO-41")
    assert_equal({ "order" => { "reference" => "PO-41" } }, requests[0].json)
    client.orders.create(reference: "PO-41", customer_id: 3)
    assert_equal({ "order" => { "reference" => "PO-41", "customer_id" => 3 } }, requests[1].json)
  end

  def test_lines
    client = client_with({ "data" => line_json }, { "data" => line_json(quantity: 9) }, CratelineClient::RawResponse.new(204, {}, ""))
    line = client.orders.add_line(41, product_id: 12, quantity: "4")
    assert_equal({ "line" => { "product_id" => 12, "quantity" => 4 } }, requests[0].json)
    assert_equal 4520, line.line_total_cents
    client.orders.update_line(41, 7, quantity: 9)
    assert_equal [:patch, "/api/v1/orders/41/lines/7"], [requests[1].method, requests[1].path]
    assert_nil client.orders.remove_line(41, 7)
    assert_equal :delete, requests[2].method
  end

  def test_submit_and_bulk_cancel
    client = client_with({ "data" => order_json(status: "submitted") }, { "data" => [4, 6] })
    assert client.orders.submit(41).submitted?
    assert_equal "/api/v1/orders/41/submit", requests[0].path
    assert_equal [4, 6], client.orders.bulk_cancel(%w[4 5 6])
    assert_equal({ "ids" => [4, 5, 6] }, requests[1].json)
  end

  def test_bulk_cancel_needs_the_feature
    client = client_with(FakeTransport.error(422, "feature_disabled", "bulk_cancel is not enabled"))
    assert_raises(CratelineClient::FeatureDisabled) { client.orders.bulk_cancel([1]) }
  end

  def test_place_an_order
    client = client_with({ "data" => order_json }, { "data" => line_json }, { "data" => line_json(id: 8) },
                         { "data" => order_json(status: "submitted", lines: [line_json, line_json(id: 8)]) })
    order = client.orders.place(reference: "PO-41", lines: [{ product_id: 12, quantity: 4 }, { product_id: 12, quantity: 4 }], submit: true)
    assert_equal ["/api/v1/orders", "/api/v1/orders/41/lines", "/api/v1/orders/41/lines", "/api/v1/orders/41/submit"], requests.map(&:path)
    assert order.submitted?
  end

  def test_place_reports_the_draft_on_failure
    client = client_with({ "data" => order_json }, FakeTransport.error(422, "validation_failed", "Product is not active"))
    error = assert_raises(CratelineClient::ValidationFailed) do
      client.orders.place(reference: "PO-41", lines: [{ product_id: 99, quantity: 1 }])
    end
    assert_equal 41, error.order_id
  end

  def test_picking_list
    client = client_with({ "data" => { "order_id" => 41, "reference" => "PO-41", "customer" => order_json["customer"],
                                       "lines" => [{ "sku" => "SKU-10012", "quantity" => 4 }], "text" => "PICKING LIST PO-41" } })
    list = client.orders.picking_list(41)
    assert_equal "Corvid Grocers", list.customer.name
    assert_equal 4, list.lines.first["quantity"]
  end

  def test_ids_are_checked
    client = client_with
    assert_raises(ArgumentError) { client.orders.find("abc") }
    assert_raises(ArgumentError) { client.orders.find(0) }
    assert_empty requests
  end
end
