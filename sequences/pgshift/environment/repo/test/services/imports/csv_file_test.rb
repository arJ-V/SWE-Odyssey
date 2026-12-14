require "test_helper"

module Imports
  class CsvFileTest < ActiveSupport::TestCase
    test "quoted fields, doubled quotes, line breaks in quotes and CRLF" do
      text = "a,b,c\r\n\"x, y\",\"say \"\"hi\"\"\",\"two\nlines\"\r\nplain,,end\n"
      assert_equal [[1, %w[a b c]], [2, ["x, y", "say \"hi\"", "two\nlines"]], [4, ["plain", "", "end"]]], CsvFile.parse(text)
    end

    test "an unclosed quote is refused" do
      assert_raises(CsvFile::Invalid) { CsvFile.parse("a,b\n\"open,2\n") }
    end

    test "lines are written so they read back" do
      values = ["Alder & Finch, Grocers", "say \"hi\"", 12.5, nil]
      assert_equal [[1, ["Alder & Finch, Grocers", "say \"hi\"", "12.5", ""]]], CsvFile.parse(CsvFile.line(values))
    end

    test "amounts in pounds become pence" do
      assert_equal 250_000, CsvFile.pence("2,500.00", line: 2, column: "limit")
      assert_equal 1050, CsvFile.pence("£10.5", line: 2, column: "price")
      assert_raises(CsvFile::Invalid) { CsvFile.pence("ten", line: 2, column: "price") }
    end
  end
end
