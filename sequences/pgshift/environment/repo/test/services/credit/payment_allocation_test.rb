require "test_helper"
require "support/credit_helpers"

module Credit
  class PaymentAllocationTest < ActiveSupport::TestCase
    include CreditHelpers

    def unmatched(customer, cents) = Payment.create!(customer: customer, amount_cents: cents, received_on: Date.current, bank_reference: "T-#{SecureRandom.hex(5)}")

    test "a payment that covers the invoice pays it" do
      invoice = overdue_invoice(overdue_days: 5)
      payment = unmatched(customer, invoice.total_cents)
      PaymentAllocation.allocate!(payment, invoice.number.downcase)
      assert_equal invoice.id, payment.reload.invoice_id
      assert_equal "paid", invoice.reload.status
    end

    test "a part payment leaves the invoice issued" do
      invoice = overdue_invoice(overdue_days: 5)
      PaymentAllocation.allocate!(unmatched(customer, invoice.total_cents - 1), invoice.number)
      assert_equal "issued", invoice.reload.status
    end

    test "another customer's invoice, or a matched payment, is refused" do
      invoice = overdue_invoice(account_code: "BRA-0002", overdue_days: 5)
      payment = unmatched(customer, 1_000)
      error = assert_raises(PaymentAllocation::Refused) { PaymentAllocation.allocate!(payment, invoice.number) }
      assert_match(/not this customer's/, error.message)
      own = overdue_invoice(overdue_days: 5)
      PaymentAllocation.allocate!(payment, own.number)
      assert_raises(PaymentAllocation::Refused) { PaymentAllocation.allocate!(payment.reload, own.number) }
    end

    test "suggestions put the closest amount first" do
      invoice = overdue_invoice(overdue_days: 5)
      far = unmatched(customer, invoice.total_cents + 5_000)
      near = unmatched(customer, invoice.total_cents)
      assert_equal [near, far], PaymentAllocation.suggestions(invoice).select { |p| [near, far].include?(p) }
    end
  end
end
