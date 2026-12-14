require "test_helper"
require_relative "../../support/factories"

module Credit
  # The nightly rebuild of the balance cache, on crateline_test's own invoices and payments.
  class RefreshBalancesTest < ActiveSupport::TestCase
    include Factories

    setup do
      @today = Date.new(2026, 11, 20)
      @customer = factory_customer
      @product = factory_product(price_cents: 10_000)
    end

    def invoice(customer = @customer, issued_on:, cases: 1, status: "issued")
      order = factory_order(customer, lines: [[@product, cases]], status: "submitted")
      factory_invoice(order, issued_at: Time.utc(issued_on.year, issued_on.month, issued_on.day, 9), status: status)
    end

    def balance(customer = @customer) = CustomerBalance.find_by(customer_id: customer.id)

    test "outstanding, overdue and the oldest due date come from open invoices net of payments" do
      late = invoice(issued_on: @today - 45, cases: 2)
      invoice(issued_on: @today - 5, cases: 1)
      factory_payment(late, amount_cents: 5_000, received_on: @today - 3)

      RefreshBalances.call(today: @today)

      row = balance
      assert_equal 25_000, row.outstanding_cents
      assert_equal 15_000, row.overdue_cents
      assert_equal late.due_on, row.oldest_due_on
      assert_equal @today - 3, row.last_payment_on
      assert row.refreshed_at
    end

    test "an invoice paid in full no longer counts towards the oldest due date" do
      paid_off = invoice(issued_on: @today - 60)
      current = invoice(issued_on: @today - 10)
      factory_payment(paid_off, amount_cents: 10_000)

      RefreshBalances.call(today: @today)

      assert_equal 10_000, balance.outstanding_cents
      assert_equal 0, balance.overdue_cents
      assert_equal current.due_on, balance.oldest_due_on
    end

    test "paid and void invoices are left out" do
      invoice(issued_on: @today - 40, status: "paid")
      invoice(issued_on: @today - 40, status: "void")
      RefreshBalances.call(today: @today)
      assert_nil balance
    end

    test "a customer with no issued invoice loses its row" do
      CustomerBalance.create!(customer: @customer, outstanding_cents: 999, overdue_cents: 0, refreshed_at: 2.days.ago)
      invoice(issued_on: @today - 40, status: "paid")
      RefreshBalances.call(today: @today)
      assert_nil balance
    end

    test "a second refresh replaces the first" do
      first = invoice(issued_on: @today - 40)
      RefreshBalances.call(today: @today)
      assert_equal 10_000, balance.outstanding_cents

      factory_payment(first, amount_cents: 4_000)
      invoice(issued_on: @today - 1, cases: 3)
      RefreshBalances.call(today: @today)
      assert_equal 36_000, balance.outstanding_cents
      assert_equal 6_000, balance.overdue_cents
    end

    test "each customer gets its own row" do
      other = factory_customer
      invoice(issued_on: @today - 40)
      invoice(other, issued_on: @today - 2, cases: 4)
      RefreshBalances.call(today: @today)
      assert_equal 10_000, balance.overdue_cents
      assert_equal 40_000, balance(other).outstanding_cents
      assert_equal 0, balance(other).overdue_cents
    end

    test "the nightly job runs the refresh" do
      invoice(issued_on: Date.current - 40)
      RefreshBalancesJob.new.run
      assert_equal 10_000, balance.outstanding_cents
    end
  end
end
