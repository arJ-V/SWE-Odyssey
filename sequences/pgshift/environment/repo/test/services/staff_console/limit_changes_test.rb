require "test_helper"
require_relative "../../support/factories"

module StaffConsole
  # Applying the quarterly limit review for the customers credit control picked.
  class LimitChangesTest < ActiveSupport::TestCase
    include Factories

    setup do
      @today = Date.new(2031, 6, 30)
      @product = factory_product(price_cents: 10_000)
    end

    # A month's invoice of `cents` for `customer`, paid `late` days after its due date.
    def paid_invoice(customer, month:, cents:, late:)
      order = factory_order(customer, lines: [[@product, cents / 10_000]], status: "submitted")
      invoice = factory_invoice(order, issued_at: Time.utc(@today.year, month, 3, 9))
      factory_payment(invoice, amount_cents: invoice.total_cents, received_on: invoice.due_on + late)
    end

    test "a prompt payer near its limit moves one step up" do
      customer = factory_customer(credit_limit_cents: 250_000)
      paid_invoice(customer, month: 4, cents: 220_000, late: 0)
      result = LimitChanges.apply!([customer.id], today: @today)
      assert_equal 500_000, customer.reload.credit_limit_cents
      assert_equal [{ customer_id: customer.id, account_code: customer.account_code, from_cents: 250_000, to_cents: 500_000 }],
                   result.applied.map { |a| a.except(:why) }
      assert_empty result.skipped
    end

    test "a late payer moves one step down" do
      customer = factory_customer(credit_limit_cents: 1_000_000)
      paid_invoice(customer, month: 3, cents: 100_000, late: 12)
      LimitChanges.apply!([customer.id], today: @today)
      assert_equal 750_000, customer.reload.credit_limit_cents
    end

    test "a customer with no reason to change is skipped and says why" do
      customer = factory_customer(credit_limit_cents: 1_000_000)
      paid_invoice(customer, month: 5, cents: 100_000, late: 1)
      result = LimitChanges.apply!([customer.id, customer.id.to_s], today: @today)
      assert_equal 1_000_000, customer.reload.credit_limit_cents
      assert_equal [{ customer_id: customer.id, account_code: customer.account_code, why: "the review suggests no change" }], result.skipped
    end

    test "a closed customer is skipped" do
      customer = factory_customer(status: "closed")
      result = LimitChanges.apply!([customer.id], today: @today)
      assert_equal "not an active customer", result.skipped.sole[:why]
      assert_equal({ applied: [], skipped: result.skipped }, result.as_json)
    end
  end
end
