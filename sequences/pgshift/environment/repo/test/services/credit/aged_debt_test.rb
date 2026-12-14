require "test_helper"
require "support/credit_helpers"

module Credit
  class AgedDebtTest < ActiveSupport::TestCase
    include CreditHelpers

    test "open invoices are aged into buckets" do
      c = customer
      late = overdue_invoice(overdue_days: 45)
      soon = overdue_invoice(overdue_days: -10)
      paid = overdue_invoice(overdue_days: 100)
      Payment.create!(customer: c, invoice: paid, amount_cents: paid.total_cents, received_on: Date.current, bank_reference: "T-#{SecureRandom.hex(4)}")
      rows = OpenInvoices.new(customer_ids: [c.id]).rows.select { |r| [late.id, soon.id, paid.id].include?(r.invoice_id) }
      buckets = OpenInvoices.age(rows, Date.current)
      assert_equal late.total_cents, buckets["31_60"]
      assert_equal soon.total_cents, buckets["current"]
      assert_equal 0, buckets["over_90"]
    end

    test "the view lists customers with a cached balance, worst first, with their hold" do
      a = customer
      b = customer("BRA-0002")
      balance!(a, outstanding: 50_000, overdue: 10_000, oldest_due_on: Date.current - 20)
      balance!(b, outstanding: 90_000, overdue: 80_000, oldest_due_on: Date.current - 70)
      Holds.place!(b, reason: "overdue", by: "key:7")
      view = AgedDebt.new
      lines = view.all.select { |l| [a.id, b.id].include?(l.customer_id) }
      assert_equal %w[BRA-0002 ALD-0001], lines.map(&:account_code)
      assert_equal "overdue", lines.first.hold_reason
      assert_equal 90_000, lines.first.outstanding_cents
      assert_operator view.totals[:customers], :>=, 2
      assert_equal %w[BRA-0002], AgedDebt.new(region: "south", min_overdue_cents: 50_000).all.map(&:account_code) & %w[ALD-0001 BRA-0002]
    end
  end
end
