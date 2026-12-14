require "test_helper"

class InvoiceTest < ActiveSupport::TestCase
  test "an issued invoice keeps its number, dates and amount" do
    invoice = make_order(status: "submitted", invoiced: true).invoice
    invoice.total_cents += 100
    invoice.number = "INV-2026-999999"
    assert_not invoice.valid?
    assert_includes invoice.errors[:total_cents], "cannot change on an issued invoice"
    assert_includes invoice.errors[:number], "cannot change on an issued invoice"
  end

  test "status and downloaded_at may change" do
    invoice = make_order(status: "submitted", invoiced: true).invoice
    invoice.status = "paid"
    invoice.downloaded_at = Time.current
    assert invoice.valid?, invoice.errors.full_messages.to_sentence
  end

  test "an invoiced order keeps its reference" do
    order = make_order(status: "submitted", invoiced: true)
    order.reload
    order.reference = "CHANGED-#{SecureRandom.hex(3)}"
    assert_not order.valid?
  end
end
