require "test_helper"
require_relative "../support/factories"

# The smaller records: keys, flags, payments, invoices, stock, queued jobs and export runs.
class RecordsTest < ActiveSupport::TestCase
  include Factories

  test "an api key needs a digest, a kind and a unique label" do
    key = ApiKey.new
    assert_not key.valid?
    %i[token_digest kind label].each { |field| assert key.errors.key?(field) }
    assert_not ApiKey.new(token_digest: "d", kind: "partner", label: "x").valid?
    assert_not ApiKey.new(token_digest: "d", kind: "staff", label: "ops-dev").valid?
  end

  test "a customer key belongs to a customer; a staff key need not" do
    digest = Crateline::ApiAuth.digest("ck_#{SecureRandom.hex(8)}")
    assert_not ApiKey.new(token_digest: digest, kind: "customer", label: "orphan").valid?
    assert ApiKey.new(token_digest: digest, kind: "customer", label: "owned", customer: factory_customer).valid?
    assert ApiKey.new(token_digest: digest, kind: "staff", label: "ops-test").valid?
    assert ApiKey.new(kind: "staff").staff?
    assert_not ApiKey.new(kind: "customer").staff?
  end

  test "the seed keys are stored as digests only" do
    key = ApiKey.find_by!(label: "alder-dev")
    assert_equal Crateline::ApiAuth.digest("ck_alder_dev"), key.token_digest
    assert_not_includes key.attributes.values.map(&:to_s), "ck_alder_dev"
  end

  test "a flag is unique per customer and name" do
    customer = factory_customer
    FeatureFlag.create!(customer: customer, name: "pdf_v2", enabled: true)
    assert_not FeatureFlag.new(customer: customer, name: "pdf_v2").valid?
    assert FeatureFlag.new(customer: factory_customer, name: "pdf_v2").valid?
  end

  test "a payment needs a positive amount, a unique bank reference and a date" do
    invoice = factory_invoice(factory_order(factory_customer, lines: [[factory_product, 1]], status: "submitted"))
    payment = factory_payment(invoice, amount_cents: 500)
    assert_not Payment.new(customer: invoice.customer, amount_cents: 0, bank_reference: "B-1", received_on: Date.current).valid?
    duplicate = Payment.new(customer: invoice.customer, amount_cents: 1, bank_reference: payment.bank_reference, received_on: Date.current)
    assert_not duplicate.valid?
    assert Payment.new(customer: invoice.customer, amount_cents: 1, bank_reference: "B-UNMATCHED", received_on: Date.current).valid?
  end

  test "invoice numbers follow INV-year-six digits" do
    invoice = factory_invoice(factory_order(factory_customer, lines: [[factory_product, 1]], status: "submitted"))
    assert_match(/\AINV-\d{4}-\d{6}\z/, invoice.number)
    invoice.number = "INV-26-1"
    assert_not invoice.valid?
  end

  test "an issued invoice may be paid or voided but its fields stay" do
    invoice = factory_invoice(factory_order(factory_customer, lines: [[factory_product, 2]], status: "submitted"))
    assert invoice.update(status: "paid")
    %i[total_cents due_on issued_at].each do |field|
      invoice.reload
      invoice[field] = field == :total_cents ? invoice.total_cents + 1 : invoice[field] + 1.day
      assert_not invoice.valid?, "#{field} should be fixed"
      assert_includes invoice.errors[field], "cannot change on an issued invoice"
    end
    assert_not Invoice.new(status: "draft").tap(&:valid?).errors[:status].empty?
  end

  test "overdue is issued and past its due date" do
    customer = factory_customer
    late = factory_invoice(factory_order(customer, lines: [[factory_product, 1]], status: "submitted"), issued_at: 45.days.ago)
    current = factory_invoice(factory_order(customer, lines: [[factory_product, 1]], status: "submitted"))
    paid = factory_invoice(factory_order(customer, lines: [[factory_product, 1]], status: "submitted"), issued_at: 60.days.ago, status: "paid")
    ids = Invoice.overdue.where(customer_id: customer.id).pluck(:id)
    assert_equal [late.id], ids
    assert_not_includes ids, current.id
    assert_not_includes ids, paid.id
  end

  test "available stock is what is on hand less what is reserved" do
    level = factory_stock(factory_product, on_hand: 12, reserved: 5)
    assert_equal 7, level.available
    level.reserved = -1
    assert_not level.valid?
  end

  test "a job needs a class and a known status" do
    assert_not Job.new(status: "queued").valid?
    assert_not Job.new(job_class: "IssueInvoiceJob", status: "sleeping").valid?
    assert Job.new(job_class: "IssueInvoiceJob", status: "queued", run_at: Time.current).valid?
  end

  test "an export run names its month as YYYY-MM" do
    assert ExportRun.new(month: "2026-11", status: "running").valid?
    assert_not ExportRun.new(month: "2026-1", status: "running").valid?
    assert_not ExportRun.new(month: "2026-11", status: "queued").valid?
  end
end
