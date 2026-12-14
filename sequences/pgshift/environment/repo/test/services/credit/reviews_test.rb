require "test_helper"
require "support/credit_helpers"

module Credit
  # The limit review, the dunning report and the ERP's on-stop file.
  class ReviewsTest < ActiveSupport::TestCase
    include CreditHelpers

    def pay!(invoice, days_after_due)
      Payment.create!(customer: invoice.customer, invoice: invoice, amount_cents: invoice.total_cents,
                      received_on: invoice.due_on + days_after_due, bank_reference: "T-#{SecureRandom.hex(5)}")
      invoice.update!(status: "paid")
    end

    test "a prompt payer near its limit is offered the next step up" do
      c = customer
      c.update!(credit_limit_cents: 5_000)
      invoice = overdue_invoice(overdue_days: 5, lines: 3)
      pay!(invoice, 0)
      s = LimitReview.new.suggestions.find { |x| x.customer_id == c.id }
      assert_equal 250_000, s.suggested_cents
      assert s.change?
      assert_match(/pays on time/, s.why)
    end

    test "a late payer, or a held one, is offered a step down but not below its balance" do
      c = customer("COR-0003")
      invoice = overdue_invoice(account_code: "COR-0003", overdue_days: 40, lines: 2)
      pay!(invoice, 20)
      s = LimitReview.new.suggestions.find { |x| x.customer_id == c.id }
      assert_equal 1_000_000, s.suggested_cents
      balance!(c, outstanding: 1_200_000)
      s = LimitReview.new.suggestions.find { |x| x.customer_id == c.id }
      assert_equal 1_500_000, s.suggested_cents
      assert_not s.change?
    end

    test "the dunning report counts what was paid after each run" do
      c = customer
      paid = overdue_invoice(overdue_days: 20)
      unpaid = overdue_invoice(overdue_days: 20)
      sent = Date.current - 10
      DunningLetter.create!(customer: c, stage: "reminder", sent_on: sent, overdue_cents: paid.total_cents + unpaid.total_cents,
                            outstanding_cents: 1, invoice_numbers: [paid.number, unpaid.number], sent_by: "job:DunningLettersJob")
      paid.update!(status: "paid")
      run = DunningReport.new(from: sent, to: sent).runs.first
      assert_equal 1, run.letters
      assert_equal({ "reminder" => 1 }, run.by_stage)
      assert_equal paid.total_cents + unpaid.total_cents, run.asked_cents
      assert_equal paid.total_cents, run.paid_cents
      assert_equal 1, run.customers_paid
    end

    test "the ERP's on-stop file lists holds placed and lifted since the last export, not the ERP's own" do
      since = 1.minute.ago
      held = customer("BRA-0002")
      Holds.place!(held, reason: "overdue", by: "key:7")
      lifted = customer("DUN-0004")
      Holds.release!(Holds.place!(lifted, reason: "manual", by: "key:7"), by: "key:7")
      Holds.place!(customer("COR-0003"), reason: "erp", by: "import:erp.csv")
      rows = Imports::ErpHoldsExport.new(since).rows.to_h { |code, stop, *| [code, stop] }
      assert_equal({ "BRA-0002" => "Y", "DUN-0004" => "N" }, rows.slice("BRA-0002", "DUN-0004", "COR-0003"))
      Dir.mktmpdir do |dir|
        path = File.join(dir, "on-stop.csv")
        Imports::ErpHoldsExport.call(path, since: since)
        assert_equal "ACCOUNT,ON STOP,REASON,SINCE", File.readlines(path).first.chomp
      end
    end
  end
end
