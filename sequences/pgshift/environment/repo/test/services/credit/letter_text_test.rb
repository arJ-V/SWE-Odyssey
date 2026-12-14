require "test_helper"
require "support/credit_helpers"

module Credit
  class LetterTextTest < ActiveSupport::TestCase
    include CreditHelpers

    test "a letter is addressed to the customer and lists its invoices" do
      c = customer
      invoice = overdue_invoice(overdue_days: 40, lines: 2)
      letter = DunningLetter.create!(customer: c, stage: "final", sent_on: Date.current, overdue_cents: invoice.total_cents,
                                     outstanding_cents: invoice.total_cents, invoice_numbers: [invoice.number], sent_by: "key:1")
      text = LetterText.lines(letter).join("\n")
      assert_includes text, "FINAL NOTICE"
      assert_includes text, c.name
      assert_includes text, "Account: ALD-0001"
      assert_includes text, invoice.number
      assert_includes text, format("Overdue: %.2f", invoice.total_cents / 100.0)
    end

    test "courtesy letters show no overdue figure" do
      letter = letter!(customer, stage: "courtesy", sent_on: Date.current)
      text = LetterText.lines(letter)
      assert_includes text, "PAYMENT DUE SOON"
      assert(text.none? { |l| l.start_with?("Overdue:") })
    end

    test "printing writes one PDF per letter and stamps it" do
      letter = letter!(customer, stage: "reminder", sent_on: Date.current)
      Dir.mktmpdir do |dir|
        assert_equal 1, LetterPrinting.call([letter], dir: dir)
        pdf = File.binread(File.join(dir, letter.file_name))
        assert pdf.start_with?("%PDF-1.4")
        assert_includes pdf, "PAYMENT REMINDER"
      end
      assert letter.reload.printed_at
    end
  end
end
