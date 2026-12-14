require "test_helper"
require "tmpdir"
require_relative "../../support/factories"

module Credit
  # The bank's daily payments file (crateline:payments): rows keyed by the bank's reference, matched to an
  # invoice of the same customer when they name one, and invoices their payments cover marked paid.
  class PaymentImportTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @other = factory_customer
      product = factory_product(price_cents: 2_000)
      @invoice = factory_invoice(factory_order(@customer, lines: [[product, 2]], status: "submitted"))
      @others_invoice = factory_invoice(factory_order(@other, lines: [[product, 1]], status: "submitted"))
      @dir = Dir.mktmpdir("payments")
    end

    teardown { FileUtils.remove_entry(@dir) }

    def file(*rows)
      path = File.join(@dir, "bank-#{SecureRandom.hex(3)}.csv")
      File.write(path, (["received_on,bank_reference,account_code,invoice_number,amount"] + rows).join("\r\n") + "\r\n")
      path
    end

    def ref = "BNK-T#{SecureRandom.hex(5).upcase}"

    test "a payment covering its invoice marks it paid; the same file twice adds nothing" do
      path = file("2031-05-02,#{ref},#{@customer.account_code},#{@invoice.number},40.00")
      result = PaymentImport.call(path)
      assert_equal [1, 1, 0, 1], [result.read, result.added, result.unmatched, result.paid]
      assert_equal "paid", @invoice.reload.status
      assert_equal 4_000, Payment.where(invoice_id: @invoice.id).sum(:amount_cents)

      again = PaymentImport.call(path)
      assert_equal [1, 0], [again.read, again.added]
    end

    test "a part payment leaves the invoice issued; an unknown account is counted, not added" do
      path = file("2031-05-02,#{ref},#{@customer.account_code},#{@invoice.number},15.50",
                  "2031-05-02,#{ref},ZZZ-0000,,9.99")
      result = PaymentImport.call(path)
      assert_equal [2, 1, 1, 0], [result.read, result.added, result.unmatched, result.paid]
      assert_equal "issued", @invoice.reload.status
      assert_equal 1_550, Payment.where(invoice_id: @invoice.id).sum(:amount_cents)
    end

    test "an invoice number of another customer is not matched" do
      reference = ref
      PaymentImport.call(file("2031-05-02,#{reference},#{@customer.account_code},#{@others_invoice.number},20.00"))
      payment = Payment.find_by!(bank_reference: reference)
      assert_equal @customer.id, payment.customer_id
      assert_nil payment.invoice_id
      assert_equal "issued", @others_invoice.reload.status
    end

    test "a file without the amount column is refused before any row is read" do
      path = File.join(@dir, "short.csv")
      File.write(path, "received_on,bank_reference,account_code\n2031-05-02,#{ref},#{@customer.account_code}\n")
      assert_raises(Imports::CsvFile::Invalid) { PaymentImport.call(path) }
    end
  end
end
