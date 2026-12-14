require "test_helper"

module Invoices
  class NumberingTest < ActiveSupport::TestCase
    test "format and parse" do
      assert_equal "INV-2026-000042", Numbering.format(2026, 42)
      assert_equal [2026, 42], Numbering.parse("INV-2026-000042")
      assert_raises(ArgumentError) { Numbering.parse("2026-42") }
    end

    test "the next number follows the year's last, without gaps" do
      make_order(status: "submitted", invoiced: true, issued_at: Time.utc(2030, 3, 1))
      year = 2030
      last = Invoice.where("number LIKE ?", "INV-#{year}-%").maximum(:number)
      assert_equal Numbering.parse(last).last + 1, Numbering.parse(Numbering.next_for(year)).last
      assert_equal "INV-2031-000001", Numbering.next_for(2031)
    end
  end
end
