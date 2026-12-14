require "test_helper"
require_relative "../../support/factories"

module Orders
  class SubmitTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @stocked = factory_product(price_cents: 2_000)
      @bought_in = factory_product(price_cents: 300)
      factory_stock(@stocked, on_hand: 10, reserved: 4)
    end

    def invoice_jobs(order) = Job.where(job_class: "IssueInvoiceJob").where("arguments->>'order_id' = ?", order.id.to_s)

    test "a draft is submitted, timestamped and queued for its invoice" do
      order = factory_order(@customer, lines: [[@bought_in, 5]])
      freeze_time do
        Submit.call(order)
        assert_equal "submitted", order.reload.status
        assert_equal Time.current, order.submitted_at
      end
      assert_equal 1, invoice_jobs(order).count
      assert_equal "queued", invoice_jobs(order).first.status
    end

    test "submitting reprices the total from the lines" do
      order = factory_order(@customer, lines: [[@bought_in, 5]])
      order.update_columns(total_cents: 1)
      Submit.call(order.reload)
      assert_equal 1_500, order.reload.total_cents
    end

    test "stocked lines are reserved; bought-in lines are not" do
      order = factory_order(@customer, lines: [[@stocked, 3], [@bought_in, 50]])
      Submit.call(order)
      assert_equal 7, reload_stock(@stocked).reserved
      assert_nil StockLevel.find_by(product_id: @bought_in.id)
    end

    test "two lines of one product are reserved together" do
      order = factory_order(@customer, lines: [[@stocked, 2], [@stocked, 4]])
      Submit.call(order)
      assert_equal 10, reload_stock(@stocked).reserved
    end

    test "an order that wants more than is available is refused and stays a draft" do
      order = factory_order(@customer, lines: [[@stocked, 7], [@bought_in, 1]])
      error = assert_raises(Crateline::Errors::Error) { Submit.call(order) }
      assert_equal :validation_failed, error.code
      assert_equal ["#{@stocked.sku}: 6 available"], error.fields["lines"]
      assert_equal "draft", order.reload.status
      assert_equal 4, reload_stock(@stocked).reserved
      assert_equal 0, invoice_jobs(order).count
    end

    test "only a draft can be submitted" do
      order = factory_order(@customer, lines: [[@bought_in, 1]])
      Submit.call(order)
      error = assert_raises(Crateline::Errors::Error) { Submit.call(order.reload) }
      assert_equal :conflict, error.code
      assert_match(/only a draft order can be submitted/, error.message)
      assert_equal 1, invoice_jobs(order).count
    end

    test "an order without lines cannot be submitted" do
      order = factory_order(@customer, lines: [])
      error = assert_raises(Crateline::Errors::Error) { Submit.call(order) }
      assert_equal :validation_failed, error.code
      assert error.fields.key?("lines")
    end

    test "the last cases go to the first order" do
      first = factory_order(@customer, lines: [[@stocked, 6]])
      second = factory_order(factory_customer, lines: [[@stocked, 1]])
      Submit.call(first)
      assert_raises(Crateline::Errors::Error) { Submit.call(second) }
      assert_equal 0, reload_stock(@stocked).available
      assert_equal "draft", second.reload.status
    end
  end
end
