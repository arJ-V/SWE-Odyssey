require "test_helper"
require_relative "../../support/factories"

module StaffConsole
  class PhoneOrdersTest < ActiveSupport::TestCase
    include Factories

    setup do
      @customer = factory_customer
      @tea = factory_product(price_cents: 1_800)
      @jam = factory_product(price_cents: 950)
    end

    test "a phone order is a draft with its lines by sku" do
      order = PhoneOrders.place!(@customer, reference: "PHONE-1",
                                            lines: [{ sku: @tea.sku.downcase, quantity: "2" }, { sku: @jam.sku, quantity: 4 }])
      assert_equal "draft", order.status
      assert_equal [@tea.id, @jam.id], order.order_lines.map(&:product_id)
      assert_equal 2 * 1_800 + 4 * 950, order.reload.total_cents
    end

    test "submit: true submits it as the customer's own submit would" do
      order = PhoneOrders.place!(@customer, reference: "PHONE-2", lines: [{ sku: @tea.sku, quantity: 1 }], submit: true)
      assert_equal "submitted", order.reload.status
      assert Job.where(job_class: "IssueInvoiceJob").where("arguments->>'order_id' = ?", order.id.to_s).exists?
    end

    test "unknown and retired skus are refused by name" do
      @jam.update!(active: false)
      error = assert_raises(PhoneOrders::Refused) do
        PhoneOrders.place!(@customer, reference: "PHONE-3", lines: [{ sku: @jam.sku, quantity: 1 }, { sku: "SKU-00000", quantity: 1 }])
      end
      assert_includes error.message, @jam.sku
      assert_includes error.fields["lines"], "SKU-00000 is not sold"
      assert_not Order.exists?(customer_id: @customer.id)
    end

    test "a customer that is not active cannot order" do
      @customer.update!(status: "closed")
      error = assert_raises(PhoneOrders::Refused) { PhoneOrders.place!(@customer, reference: "PHONE-4", lines: [{ sku: @tea.sku, quantity: 1 }]) }
      assert_equal ["is closed"], error.fields["customer_id"]
    end

    test "an order needs lines, and not too many" do
      assert_raises(PhoneOrders::Refused) { PhoneOrders.place!(@customer, reference: "PHONE-5", lines: []) }
      many = Array.new(PhoneOrders::MAX_LINES + 1) { { sku: @tea.sku, quantity: 1 } }
      assert_raises(PhoneOrders::Refused) { PhoneOrders.place!(@customer, reference: "PHONE-6", lines: many) }
    end

    test "a bad line leaves no order behind" do
      assert_raises(ActiveRecord::RecordInvalid) do
        PhoneOrders.place!(@customer, reference: "PHONE-7", lines: [{ sku: @tea.sku, quantity: 1 }, { sku: @jam.sku, quantity: 0 }])
      end
      assert_not Order.exists?(customer_id: @customer.id, reference: "PHONE-7")
    end
  end

  class CustomerSearchTest < ActiveSupport::TestCase
    include Factories

    def codes(params) = CustomerSearch.new(params).scope.where(id: @ids).pluck(:account_code)

    setup do
      @north = factory_customer(region: "north")
      @south = factory_customer(region: "south")
      @closed = factory_customer(region: "south", status: "closed")
      @ids = [@north, @south, @closed].map(&:id)
    end

    test "an account code matches exactly, in any case" do
      assert_equal [@south.account_code], codes(q: @south.account_code.downcase)
      assert_empty codes(q: @south.account_code[0, 5])
    end

    test "region and status filter, and results come by account code" do
      assert_equal [@south, @closed].map(&:account_code).sort, codes(region: "south")
      assert_equal [@closed.account_code], codes(region: "south", status: "closed")
      assert_equal [@north, @south, @closed].map(&:account_code).sort, codes({})
    end

    test "blank filters are ignored" do
      assert_equal 3, codes(q: "  ", region: "", status: nil, partner: "", on_hold: "").size
    end

    test "partner filters by an active endpoint" do
      PartnerEndpoint.create!(customer: @north, url: "https://pos.example/hooks", secret: PartnerEndpoint.new_secret,
                            active: true, created_by: "key:1")
      assert_equal [@north.account_code], codes(partner: "true")
      assert_equal [@south, @closed].map(&:account_code).sort, codes(partner: "false")
    end
  end
end
