require "date"

class ModelsTest < Minitest::Test
  def test_order_converts_its_fields
    order = CratelineClient::Order.new(order_json(lines: [line_json, line_json(id: 8, quantity: 2)]))
    assert_equal 41, order.id
    assert_equal Time.utc(2026, 10, 5, 9, 12), order.placed_at
    assert_nil order.submitted_at
    assert_instance_of CratelineClient::CustomerRef, order.customer
    assert_equal "Corvid Grocers", order.customer_name
    assert_equal [7, 8], order.lines.map(&:id)
    assert_equal 6, order.cases
    assert order.draft?
    refute order.shipped?
    assert order.lines?
    assert_equal "45.20", order.total
  end

  def test_a_listed_order_has_no_lines
    order = CratelineClient::Order.new(order_json)
    refute order.lines?
    assert_nil order.lines
    assert_equal 0, order.cases
  end

  def test_fields_the_gem_does_not_know_stay_readable
    order = CratelineClient::Order.new(order_json(delivery_slot: "am"))
    assert_equal "am", order["delivery_slot"]
    assert order.key?(:delivery_slot)
    assert_equal "am", order.to_h["delivery_slot"]
    refute order.respond_to?(:delivery_slot)
  end

  def test_customer
    c = CratelineClient::Customer.new("id" => 1, "account_code" => "ALD-0001", "name" => "Alder Foods",
                                      "legal_name" => "Alder Foods Ltd", "status" => "on_hold",
                                      "credit_limit_cents" => 500_000, "outstanding_cents" => 12_345)
    assert_equal "Alder Foods", c.display_name
    assert_equal "Alder Foods (ALD-0001)", c.label
    refute c.active?
    assert_equal 12_345, c.outstanding_cents
    assert_equal CratelineClient::CustomerRef.new("id" => 1, "account_code" => "ALD-0001", "name" => "Alder Foods"), c.ref
    assert_equal "ALD-0001 Alder Foods", c.ref.to_s
  end

  def test_invoice_overdue
    inv = CratelineClient::Invoice.new("id" => 2, "number" => "INV-2026-000412", "status" => "issued",
                                       "due_on" => "2026-10-31", "total_cents" => 99_000, "downloaded_at" => nil)
    assert_equal Date.new(2026, 10, 31), inv.due_on
    refute inv.overdue?(Date.new(2026, 10, 31))
    assert inv.overdue?(Date.new(2026, 11, 1))
    refute inv.downloaded?
    paid = CratelineClient::Invoice.new(inv.to_h.merge("status" => "paid"))
    refute paid.overdue?(Date.new(2027, 1, 1))
    assert_equal "990.00", inv.total
  end

  def test_credit
    credit = CratelineClient::Credit.new("credit_limit_cents" => 100, "outstanding_cents" => 150, "overdue_cents" => 0,
                                         "oldest_due_on" => "2026-09-30", "refreshed_at" => "2026-10-05T02:00:00Z")
    assert credit.over_limit?
    refute credit.overdue?
    assert_equal Date.new(2026, 9, 30), credit.oldest_due_on
  end

  def test_booleans_and_hashes
    flag = CratelineClient::Flag.new("name" => "pdf_v2", "enabled" => true)
    assert flag.enabled?
    event = CratelineClient::AuditEvent.new("changed" => { "status" => "submitted" }, "occurred_at" => "2026-10-05T09:00:00Z")
    assert_equal ["status"], event.changed_columns
  end

  def test_equality_and_inspect
    a = CratelineClient::Product.new("id" => 1, "sku" => "SKU-10012", "price_cents" => 1130)
    b = CratelineClient::Product.new(id: 1, sku: "SKU-10012", price_cents: 1130)
    assert_equal a, b
    assert_equal 1, [a, b].uniq.size
    assert_match(/#<CratelineClient::Product id=1 sku="SKU-10012"/, a.inspect)
    assert_equal "11.30", a.price
  end

  def test_money
    assert_equal "0.05", CratelineClient::Money.format(5)
    assert_equal "1,234,567.89", CratelineClient::Money.format(123_456_789)
    assert_equal "-5.00", CratelineClient::Money.format(-500)
    assert_nil CratelineClient::Money.format(nil)
  end

  def test_bad_values_raise
    assert_raises(ArgumentError) { CratelineClient::Order.new("placed_at" => "yesterday").placed_at }
  end
end
