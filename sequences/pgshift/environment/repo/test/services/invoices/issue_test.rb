require "test_helper"
require_relative "../../support/factories"

module Invoices
  class IssueTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @order = factory_order(@customer, lines: [[factory_product(price_cents: 4_995), 2]], status: "submitted")
    end

    test "a submitted order's invoice is issued with 30 days' terms" do
      freeze_time do
        invoice = Issue.call(@order)
        assert invoice.persisted?
        assert_equal "issued", invoice.status
        assert_equal 9_990, invoice.total_cents
        assert_equal Time.current, invoice.issued_at
        assert_equal Date.current + Issue::TERMS_DAYS, invoice.due_on
        assert_equal @customer, invoice.customer
        assert_equal Time.current.year, Numbering.parse(invoice.number).first
      end
    end

    test "issuing twice returns the same invoice" do
      first = Issue.call(@order)
      assert_no_difference(-> { Invoice.count }) do
        assert_equal first, Issue.call(@order.reload)
      end
    end

    test "consecutive invoices take consecutive numbers" do
      other = factory_order(@customer, lines: [[factory_product, 1]], status: "submitted")
      first = Numbering.parse(Issue.call(@order).number).last
      second = Numbering.parse(Issue.call(other).number).last
      assert_equal first + 1, second
    end

    test "a customer on hold is not invoiced until the hold is lifted" do
      @customer.update!(status: "on_hold")
      assert_nil Issue.call(@order)
      assert_nil @order.reload.invoice

      @customer.update!(status: "active")
      assert Issue.call(@order.reload)
    end

    test "the invoice job issues the order's invoice" do
      IssueInvoiceJob.new.run(order_id: @order.id)
      assert_equal 9_990, @order.reload.invoice.total_cents
    end

    test "the invoice job fails for an order that does not exist" do
      assert_raises(ActiveRecord::RecordNotFound) { IssueInvoiceJob.new.run(order_id: -1) }
    end
  end

  class PdfLinesTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      order = factory_order(@customer, lines: [[factory_product(price_cents: 1_234), 1]], status: "submitted",
                                       reference: "PO-PDF-1")
      @invoice = factory_invoice(order, issued_at: Time.utc(2026, 10, 2, 9))
    end

    test "the invoice's body lists account, order, dates, total and status" do
      lines = Pdf.lines(@invoice)
      assert_includes lines, "Account: #{@customer.account_code}"
      assert_includes lines, "Order: PO-PDF-1"
      assert_includes lines, "Issued: 2026-10-02"
      assert_includes lines, "Due: 2026-11-01"
      assert_includes lines, "Total: 12.34"
      assert_includes lines, "Status: issued"
    end

    test "the 2026 layout puts the number and the due date in the header" do
      assert_equal "Crateline Wholesale - Invoice", Pdf.lines(@invoice).first
      FeatureFlag.create!(customer: @customer, name: "pdf_v2", enabled: true)
      header = Pdf.lines(@invoice).first(4)
      assert_equal "INVOICE #{@invoice.number}", header.first
      assert_includes header, @customer.legal_name
      assert_includes header, "Due 2026-11-01"
    end
  end
end
