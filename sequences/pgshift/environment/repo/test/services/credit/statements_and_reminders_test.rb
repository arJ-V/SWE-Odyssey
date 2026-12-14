require "test_helper"
require_relative "../../support/factories"

module Credit
  class AccountStatementTest < ActiveSupport::TestCase
    include Factories

    setup do
      @today = Date.new(2031, 3, 12)
      @customer = factory_customer
      @product = factory_product(price_cents: 5_000)
    end

    def invoice(issued_on, cases: 1)
      order = factory_order(@customer, lines: [[@product, cases]], status: "submitted")
      factory_invoice(order, issued_at: Time.utc(issued_on.year, issued_on.month, issued_on.day, 9))
    end

    test "open invoices show what is left to pay and how late they are" do
      late = invoice(@today - 50, cases: 3)
      current = invoice(@today - 3)
      factory_payment(late, amount_cents: 6_000, received_on: @today - 2)

      json = AccountStatement.new(@customer, today: @today).as_json
      rows = json[:open_invoices].index_by { |r| r[:number] }
      assert_equal 9_000, rows[late.number][:open_cents]
      assert_equal 20, rows[late.number][:days_overdue]
      assert_equal 0, rows[current.number][:days_overdue]
      assert_equal 14_000, json[:outstanding_cents]
      assert_equal json[:outstanding_cents], json[:buckets].values.sum
      assert_equal @today.iso8601, json[:as_of]
    end

    test "payments of the last sixty days are listed, allocated or not" do
      inv = invoice(@today - 20)
      factory_payment(inv, amount_cents: 1_000, received_on: @today - 10)
      Payment.create!(customer: @customer, amount_cents: 700, received_on: @today - 1, bank_reference: "BANK-UNALLOC-1")
      Payment.create!(customer: @customer, amount_cents: 300, received_on: @today - 61, bank_reference: "BANK-OLD-1")

      payments = AccountStatement.new(@customer, today: @today).as_json[:recent_payments]
      assert_equal [1_000, 700], payments.map { |p| p[:amount_cents] }
      assert_equal [inv.number, nil], payments.map { |p| p[:invoice_number] }
    end

    test "the printed statement marks overdue invoices and says when nothing was paid" do
      late = invoice(@today - 45)
      lines = AccountStatement.new(@customer, today: @today).lines
      assert_includes lines, "Account: #{@customer.account_code}"
      assert_includes lines, "As of 12 March 2031"
      assert(lines.any? { |l| l.start_with?(late.number) && l.end_with?("overdue") })
      assert_includes lines, "(none)"
      assert_match(/\ATotal\s+50\.00\z/, lines.last)
    end

    test "a customer that owes nothing has an empty statement" do
      json = AccountStatement.new(@customer, today: @today).as_json
      assert_empty json[:open_invoices]
      assert_equal 0, json[:outstanding_cents]
      assert AccountStatement.new(@customer, today: @today).pdf.start_with?("%PDF-")
    end
  end

  class StatementRemindersTest < ActiveSupport::TestCase
    include Factories

    setup do
      @today = Date.new(2031, 3, 6)
      @product = factory_product(price_cents: 6_000)
    end

    # An invoice of `customer` falling due `due_in` days after today (30 days' terms).
    def invoice(customer, due_in:, cases: 2)
      issued = @today - (30 - due_in)
      order = factory_order(customer, lines: [[@product, cases]], status: "submitted")
      factory_invoice(order, issued_at: Time.utc(issued.year, issued.month, issued.day, 9))
    end

    def letters(customer) = DunningLetter.where(customer_id: customer.id, stage: "courtesy")

    test "a customer with invoices due this week and nothing overdue gets one courtesy letter" do
      customer = factory_customer
      soon = invoice(customer, due_in: 5)
      invoice(customer, due_in: 20)

      assert_equal 1, StatementReminders.call(today: @today, by: "task:test")
      letter = letters(customer).sole
      assert_equal [soon.number], letter.invoice_numbers
      assert_equal soon.due_on, letter.oldest_due_on
      assert_equal 24_000, letter.outstanding_cents
      assert_equal 0, letter.overdue_cents
      assert_equal "task:test", letter.sent_by
    end

    test "at most one courtesy letter a week" do
      customer = factory_customer
      invoice(customer, due_in: 3)
      StatementReminders.call(today: @today, by: "task:test")
      assert_equal 0, StatementReminders.call(today: @today, by: "task:test")
      assert_equal 0, StatementReminders.call(today: @today + 2, by: "task:test")
      assert_equal 1, letters(customer).count
    end

    test "customers with something overdue are left to dunning" do
      customer = factory_customer
      invoice(customer, due_in: 4)
      invoice(customer, due_in: -2)
      StatementReminders.call(today: @today, by: "task:test")
      assert_empty letters(customer)
    end

    test "small sums, far-off dates and customers on hold are skipped" do
      small = factory_customer
      invoice(small, due_in: 2, cases: 1)
      later = factory_customer
      invoice(later, due_in: 10)
      held = factory_customer(status: "on_hold")
      invoice(held, due_in: 2)

      StatementReminders.call(today: @today, by: "task:test")
      [small, later, held].each { |c| assert_empty letters(c), "#{c.account_code} should get no letter" }
    end
  end
end
