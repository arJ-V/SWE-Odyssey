require "test_helper"
require_relative "../support/factories"

# An order from the partner API to cash: placed and submitted with a customer key, invoiced by the
# worker, paid, and seen by credit control. Each step is the real path (API, JobRunner, services); the
# worker sees only this test's jobs.
class OrderToCashTest < ActionDispatch::IntegrationTest
  include Factories

  setup do
    Job.where(status: "queued").update_all(run_at: 1.year.from_now)
    @customer = Customer.find_by!(account_code: "ALD-0001")
    @stocked = factory_product(price_cents: 3_250)
    factory_stock(@stocked, on_hand: 40)
    @bought_in = factory_product(price_cents: 1_100)
  end

  def auth = { "Authorization" => "Bearer #{customer_token}" }

  # Runs every job that is due now (Postgres's now() is the test transaction's start: jobs are moved
  # a minute back first).
  def work_off
    Job.where(status: "queued").where("run_at <= ?", 1.year.from_now - 1.day).update_all(run_at: 1.minute.ago)
    runner = Crateline::JobRunner.new(threads: 1, poll: 0)
    count = 0
    count += 1 while runner.work_one
    count
  end

  def place_order(lines)
    post "/api/v1/orders", params: { order: { reference: "PO-O2C-#{SecureRandom.hex(3)}" } }, headers: auth, as: :json
    assert_response :created
    id = response.parsed_body.dig("data", "id")
    lines.each do |product, quantity|
      post "/api/v1/orders/#{id}/lines", params: { line: { product_id: product.id, quantity: quantity } }, headers: auth, as: :json
      assert_response :created
    end
    Order.find(id)
  end

  test "an order is placed, submitted, invoiced, paid and leaves the balance" do
    order = place_order([[@stocked, 4], [@bought_in, 10]])
    assert_equal 4 * 3_250 + 10 * 1_100, order.total_cents

    post "/api/v1/orders/#{order.id}/submit", headers: auth, as: :json
    assert_response :ok
    assert_equal 4, reload_stock(@stocked).reserved

    assert_equal 1, work_off
    invoice = order.reload.invoice
    assert_equal order.total_cents, invoice.total_cents
    assert_equal "issued", invoice.status
    assert_equal Date.current + Invoices::Issue::TERMS_DAYS, invoice.due_on
    assert_equal "done", Job.where(job_class: "IssueInvoiceJob").where("arguments->>'order_id' = ?", order.id.to_s).sole.status

    Credit::RefreshBalances.call
    assert_equal invoice.total_cents, CustomerBalance.find(@customer.id).outstanding_cents

    factory_payment(invoice, amount_cents: invoice.total_cents)
    Credit::RefreshBalances.call
    open = Credit::OpenInvoices.new(customer_ids: [@customer.id]).rows.map(&:invoice_id)
    assert_not_includes open, invoice.id
  end

  test "a customer on hold is invoiced only once the hold is lifted" do
    @customer.update!(status: "on_hold")
    order = place_order([[@bought_in, 1]])
    post "/api/v1/orders/#{order.id}/submit", headers: auth, as: :json
    assert_response :ok

    work_off
    assert_nil order.reload.invoice

    @customer.update!(status: "active")
    IssueInvoiceJob.enqueue(run_at: 1.minute.ago, order_id: order.id)
    work_off
    assert order.reload.invoice
  end

  test "an order short of stock stays a draft and reserves nothing" do
    order = place_order([[@stocked, 41]])
    post "/api/v1/orders/#{order.id}/submit", headers: auth, as: :json
    assert_response :unprocessable_entity
    assert_equal ["#{@stocked.sku}: 40 available"], response.parsed_body.dig("error", "fields", "lines")
    assert_equal "draft", order.reload.status
    assert_equal 0, reload_stock(@stocked).reserved
    assert_equal 0, work_off
  end

  test "a price change reaches drafts through the reprice job, not submitted orders" do
    draft = place_order([[@bought_in, 2]])
    submitted = place_order([[@bought_in, 2]])
    post "/api/v1/orders/#{submitted.id}/submit", headers: auth, as: :json
    work_off

    @bought_in.update!(price_cents: 1_300)
    [draft, submitted].each { |o| RepriceOrderJob.enqueue(run_at: 1.minute.ago, order_id: o.id) }
    assert_equal 2, work_off
    assert_equal 2_600, draft.reload.total_cents
    assert_equal 2_200, submitted.reload.total_cents
    assert_equal 2_200, submitted.invoice.total_cents
  end

  test "cancelling a submitted order before its invoice gives its stock back" do
    order = place_order([[@stocked, 6]])
    post "/api/v1/orders/#{order.id}/submit", headers: auth, as: :json
    assert_equal 6, reload_stock(@stocked).reserved

    staff = { "Authorization" => "Bearer #{staff_token}" }
    post "/api/v1/orders/bulk_cancel", params: { ids: [order.id] }, headers: staff, as: :json
    assert_response :ok
    assert_equal 0, reload_stock(@stocked).reserved
    assert_equal "cancelled", order.reload.status

    # Its invoice job was queued at submit; the worker runs it and invoices nothing.
    assert_operator work_off, :>=, 1
    assert_nil order.reload.invoice
  end
end
