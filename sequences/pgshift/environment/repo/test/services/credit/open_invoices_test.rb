require "test_helper"
require_relative "../../support/factories"

module Credit
  # What each customer owes now, invoice by invoice, and the ageing buckets credit control reads.
  class OpenInvoicesTest < ActiveSupport::TestCase
    include Factories

    setup do
      @today = Date.new(2031, 5, 20)
      @customer = factory_customer
      @product = factory_product(price_cents: 1_000)
    end

    def invoice(customer = @customer, due_on:, cases: 1, status: "issued")
      issued = due_on - 30
      order = factory_order(customer, lines: [[@product, cases]], status: "submitted")
      factory_invoice(order, issued_at: Time.utc(issued.year, issued.month, issued.day, 9), status: status)
    end

    def rows(customer = @customer) = OpenInvoices.new(as_of: @today, customer_ids: [customer.id]).rows

    test "an issued invoice is open for what payments have not covered" do
      inv = invoice(due_on: @today - 4, cases: 5)
      factory_payment(inv, amount_cents: 1_500)
      factory_payment(inv, amount_cents: 500)
      row = rows.sole
      assert_equal inv.id, row.invoice_id
      assert_equal 5_000, row.total_cents
      assert_equal 3_000, row.open_cents
      assert_equal @today - 34, row.issued_on
      assert_equal 4, row.days_overdue(@today)
      assert row.overdue?(@today)
    end

    test "paid-up, paid and void invoices are not open" do
      covered = invoice(due_on: @today - 10)
      factory_payment(covered, amount_cents: 1_000)
      invoice(due_on: @today - 10, status: "paid")
      invoice(due_on: @today - 10, status: "void")
      assert_empty rows
    end

    test "rows come by customer, then due date" do
      later = invoice(due_on: @today + 5)
      sooner = invoice(due_on: @today - 5)
      assert_equal [sooner.id, later.id], rows.map(&:invoice_id)
    end

    test "by_customer groups each customer's rows" do
      other = factory_customer
      invoice(due_on: @today)
      invoice(other, due_on: @today, cases: 2)
      grouped = OpenInvoices.new(as_of: @today, customer_ids: [@customer.id, other.id]).by_customer
      assert_equal [@customer.id, other.id].sort, grouped.keys.sort
      assert_equal 2_000, grouped[other.id].sum(&:open_cents)
    end

    test "an invoice due today is current, not overdue" do
      invoice(due_on: @today)
      row = rows.sole
      assert_equal 0, row.days_overdue(@today)
      assert_not row.overdue?(@today)
    end

    test "ageing puts each open amount in its bucket" do
      { 0 => 1, -3 => 2, 15 => 3, 45 => 4, 75 => 5, 120 => 6 }.each do |days_late, cases|
        invoice(due_on: @today - days_late, cases: cases)
      end
      buckets = OpenInvoices.age(rows, @today)
      assert_equal({ "current" => 3_000, "1_30" => 3_000, "31_60" => 4_000, "61_90" => 5_000, "over_90" => 6_000 }, buckets)
    end

    test "ageing with nothing open is all zeros" do
      assert_equal OpenInvoices::BUCKETS.map(&:first), OpenInvoices.age([], @today).keys
      assert(OpenInvoices.age([], @today).values.all?(&:zero?))
    end

    test "boundaries: 30 days late is 1-30, 31 is 31-60, 90 is 61-90, 91 is over 90" do
      { 30 => "1_30", 31 => "31_60", 60 => "31_60", 61 => "61_90", 90 => "61_90", 91 => "over_90" }.each do |late, bucket|
        row = OpenInvoices::Row.new(due_on: @today - late, open_cents: 100)
        assert_equal 100, OpenInvoices.age([row], @today)[bucket], "#{late} days late should be #{bucket}"
      end
    end
  end
end
