require "test_helper"
require "support/credit_helpers"

class CreditJobsTest < ActiveSupport::TestCase
  include CreditHelpers

  def with_print_dir
    before = ENV["CRATELINE_PRINT_DIR"]
    Dir.mktmpdir do |dir|
      ENV["CRATELINE_PRINT_DIR"] = dir
      yield dir
    end
  ensure
    ENV["CRATELINE_PRINT_DIR"] = before
  end

  test "the dunning run sends and prints its letters as the job" do
    overdue_invoice(account_code: "COR-0003", overdue_days: 33, lines: 3)
    with_print_dir do |dir|
      DunningLettersJob.new.run(today: Date.current.iso8601)
      letter = DunningLetter.find_by!(customer_id: customer("COR-0003").id, sent_on: Date.current)
      assert_equal "final", letter.stage
      assert_equal "job:DunningLettersJob", letter.sent_by
      assert File.exist?(File.join(dir, Date.current.iso8601, letter.file_name))
    end
  end

  test "courtesy letters go to customers with invoices due this week and nothing overdue" do
    overdue_invoice(account_code: "DUN-0004", overdue_days: -3, lines: 3)
    overdue_invoice(account_code: "BRA-0002", overdue_days: -3, lines: 3)
    overdue_invoice(account_code: "BRA-0002", overdue_days: 2, lines: 3)
    with_print_dir { StatementRemindersJob.new.run(today: Date.current.iso8601) }
    courtesy = DunningLetter.where(stage: "courtesy", sent_on: Date.current).includes(:customer).map { |l| l.customer.account_code }
    assert_includes courtesy, "DUN-0004"
    assert_not_includes courtesy, "BRA-0002"
  end

  test "the hold review job lifts over-limit holds the figures allow" do
    c = customer("BRA-0002")
    Credit::Holds.place!(c, reason: "over_limit", by: "key:7")
    balance!(c, outstanding: 0)
    assert_equal 1, CreditHoldsJob.new.run
    assert_equal "job:CreditHoldsJob", CreditHold.for_customer(c.id).order(:id).last.released_by
  end
end
