require "test_helper"
require "support/credit_helpers"

class DunningLetterTest < ActiveSupport::TestCase
  include CreditHelpers

  test "stages rank courtesy, reminder, final, stop" do
    assert_equal %w[courtesy reminder final stop], DunningLetter::STAGES.sort_by { |s| DunningLetter.rank(s) }
    assert_equal(-1, DunningLetter.rank("bogus"))
  end

  test "one letter of a stage per customer and day" do
    c = customer
    letter!(c, stage: "reminder", sent_on: Date.current)
    dup = DunningLetter.new(customer: c, stage: "reminder", sent_on: Date.current, overdue_cents: 1, outstanding_cents: 1, sent_by: "x")
    assert_not dup.valid?
    assert letter!(c, stage: "final", sent_on: Date.current).persisted?
  end

  test "the file name says whose letter, when and which" do
    letter = letter!(customer, stage: "final", sent_on: Date.new(2031, 3, 3))
    assert_equal "ALD-0001-2031-03-03-final.pdf", letter.file_name
  end
end
