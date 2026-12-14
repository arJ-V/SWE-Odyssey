require "test_helper"
require_relative "../../support/factories"

module Crateline
  class ErrorsTest < ActiveSupport::TestCase
    test "each code has its HTTP status" do
      assert_equal 404, Errors::Error.new(:not_found).status
      assert_equal 409, Errors::Error.new(:conflict).status
      assert_equal 422, Errors::Error.new(:validation_failed).status
    end

    test "a code without a message reads as words" do
      assert_equal "bad request", Errors::Error.new(:bad_request).message
    end

    test "an unknown code is a programming error" do
      assert_raises(ArgumentError) { Errors::Error.new(:teapot) }
    end

    test "raise! carries the fields" do
      error = assert_raises(Errors::Error) { Errors.raise!(:validation_failed, "bad", fields: { "qty" => ["is low"] }) }
      assert_equal({ "qty" => ["is low"] }, error.fields)
    end

    test "invalid! turns a record's errors into fields" do
      customer = Customer.new
      customer.valid?
      error = assert_raises(Errors::Error) { Errors.invalid!(customer) }
      assert_equal :validation_failed, error.code
      assert error.fields.key?("account_code")
      assert_includes error.message, "Account code"
    end

    test "the body is the API's error envelope" do
      body = Errors.body(Errors::Error.new(:forbidden, "a staff key is required"))
      assert_equal({ error: { code: "forbidden", message: "a staff key is required", fields: {} } }, body)
    end
  end

  class ApiAuthTest < ActiveSupport::TestCase
    test "a bearer token is read from the header, by its prefix" do
      assert_equal "ck_abc", ApiAuth.token_from("Bearer ck_abc")
      assert_equal "sk_abc", ApiAuth.token_from("Bearer   sk_abc")
      assert_nil ApiAuth.token_from("Bearer pk_abc")
      assert_nil ApiAuth.token_from("Basic ck_abc")
      assert_nil ApiAuth.token_from("Bearer ck_abc extra")
      assert_nil ApiAuth.token_from(nil)
    end

    test "only the sha256 of a token is compared" do
      assert_equal 64, ApiAuth.digest("ck_alder_dev").length
      assert_equal ApiAuth.digest("x"), ApiAuth.digest("x")
      assert_not_equal ApiAuth.digest("x"), ApiAuth.digest("y")
    end

    test "the development keys authenticate as their customer or as staff" do
      customer_key = ApiAuth.authenticate("Bearer ck_alder_dev")
      assert_equal "ALD-0001", customer_key.customer.account_code
      assert_not customer_key.staff?
      assert ApiAuth.authenticate("Bearer sk_ops_dev").staff?
      assert_nil ApiAuth.authenticate("Bearer ck_nobody")
      assert_nil ApiAuth.authenticate("")
    end
  end

  class FlagsTest < ActiveSupport::TestCase
    include Factories

    test "flags are declared in config/flags.yml" do
      assert_includes Flags.declared.keys, "bulk_cancel"
      assert_includes Flags.declared.keys, "pdf_v2"
      Flags.declared.each_value { |flag| assert flag["owner"].present?, "#{flag['name']} needs an owner" }
    end

    test "reading an undeclared flag raises" do
      assert_raises(Flags::Undeclared) { Flags.enabled?(:teleport, factory_customer) }
    end

    test "a flag is off without a row, on with an enabled row" do
      customer = factory_customer
      assert_not Flags.enabled?(:bulk_cancel, customer)
      FeatureFlag.create!(customer: customer, name: "bulk_cancel", enabled: false)
      assert_not Flags.enabled?(:bulk_cancel, customer)
      FeatureFlag.where(customer: customer).update_all(enabled: true)
      assert Flags.enabled?("bulk_cancel", customer)
      assert_not Flags.enabled?(:bulk_cancel, factory_customer)
      assert_not Flags.enabled?(:bulk_cancel, nil)
    end
  end

  class PdfWriterTest < ActiveSupport::TestCase
    test "a document is a PDF with a cross-reference table" do
      pdf = PdfWriter.render(["Hello", "World"])
      assert pdf.start_with?("%PDF-1.4\n")
      assert pdf.end_with?("%%EOF\n")
      assert_includes pdf, "(Hello) Tj T*"
      xref = pdf[/startxref\n(\d+)\n/, 1].to_i
      assert pdf[xref..].start_with?("xref\n")
    end

    test "each object's offset in the table is where the object starts" do
      pdf = PdfWriter.render(%w[a b c])
      offsets = pdf.scan(/^(\d{10}) 00000 n $/).flatten.map(&:to_i)
      offsets.each_with_index { |offset, i| assert pdf[offset..].start_with?("#{i + 1} 0 obj") }
    end

    test "long documents run to more pages" do
      pdf = PdfWriter.render(Array.new(PdfWriter::LINES_PER_PAGE * 2 + 1) { |i| "line #{i}" })
      assert_includes pdf, "/Count 3"
      assert_includes PdfWriter.render([]), "/Count 1"
    end

    test "parentheses and backslashes are escaped; accents are folded to ASCII" do
      pdf = PdfWriter.render(["Total (net) \\ 5", "Café crème"])
      assert_includes pdf, "(Total \\(net\\) \\\\ 5) Tj"
      assert_includes pdf, "(Cafe creme) Tj"
      assert pdf.ascii_only?
    end
  end
end
