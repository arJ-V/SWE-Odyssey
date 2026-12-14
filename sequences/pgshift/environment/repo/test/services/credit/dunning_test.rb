require "test_helper"
require "support/credit_helpers"

module Credit
  class DunningTest < ActiveSupport::TestCase
    include CreditHelpers

    def plan_for(c, today: Date.current) = Dunning.new(today: today, customer_ids: [c.id]).plan

    test "the stage follows the oldest overdue invoice" do
      assert_nil Dunning.stage_for(3)
      assert_equal "reminder", Dunning.stage_for(7)
      assert_equal "final", Dunning.stage_for(30)
      assert_equal "stop", Dunning.stage_for(60)
    end

    test "a customer with an invoice past its grace gets a reminder listing it" do
      c = customer
      invoice = overdue_invoice(overdue_days: 10, lines: 3)
      overdue_invoice(overdue_days: -5)
      plan = plan_for(c)
      assert_equal 1, plan.size
      assert_equal "reminder", plan.first.stage
      assert_equal [invoice.number], plan.first.invoice_numbers
      assert_operator plan.first.outstanding_cents, :>, plan.first.overdue_cents
    end

    test "nothing within the grace week, nothing below the minimum" do
      c = customer
      overdue_invoice(overdue_days: 3, lines: 3)
      assert_empty plan_for(c)
      small = overdue_invoice(overdue_days: 20)
      small.update_columns(total_cents: Dunning::MIN_OVERDUE_CENTS - 1)
      assert_empty plan_for(c)
    end

    test "a letter is repeated after four weeks, and sent at once when the stage rises" do
      c = customer
      overdue_invoice(overdue_days: 35, lines: 3)
      letter!(c, stage: "final", sent_on: Date.current - 7)
      assert_empty plan_for(c)
      letter!(c, stage: "reminder", sent_on: Date.current - 40)
      DunningLetter.where(customer_id: c.id, stage: "final").update_all(sent_on: Date.current - 28)
      assert_equal "final", plan_for(c).first.stage
      DunningLetter.where(customer_id: c.id, stage: "final").delete_all
      letter!(c, stage: "reminder", sent_on: Date.current - 3)
      assert_equal "final", plan_for(c).first.stage
    end

    test "customers disputing their invoices are not dunned" do
      c = customer
      overdue_invoice(overdue_days: 45, lines: 3)
      Holds.place!(c, reason: "dispute", by: "key:7")
      assert_empty plan_for(c)
    end

    test "a run sends each letter once a day" do
      c = customer
      overdue_invoice(overdue_days: 70, lines: 3)
      letters = Dunning.new(customer_ids: [c.id]).run!(by: "job:DunningLettersJob")
      assert_equal ["stop"], letters.map(&:stage)
      assert_equal "job:DunningLettersJob", letters.first.sent_by
      assert_empty Dunning.new(customer_ids: [c.id]).run!(by: "job:DunningLettersJob")
    end
  end
end
