require "test_helper"
require "support/credit_helpers"

module Imports
  class PriceListTest < ActiveSupport::TestCase
    include CreditHelpers

    def prices_csv(product, price, extra = [])
      csv_file("sku,price,title,unit", "#{product.sku},#{price},,", *extra, name: "prices-#{SecureRandom.hex(3)}")
    end

    test "a price file becomes a draft list and changes nothing yet" do
      oats = Product.find_by!(sku: "SKU-90001")
      path = prices_csv(oats, "31.50", ["SKU-90777,12.00,Test Pearl Barley,10 kg bag"])
      list = PriceList.call(path, effective_on: Date.current + 7, by: "import:prices.csv").list
      assert_equal "draft", list.status
      assert_equal 2, list.items_count
      assert_equal 1, list.new_products_count
      assert_equal oats.price_cents, list.items.find_by!(sku: "SKU-90001").previous_cents
      assert_equal 3150, list.items.find_by!(sku: "SKU-90001").price_cents
      assert_equal oats.price_cents, oats.reload.price_cents
      assert_raises(PriceList::Refused) { PriceList.call(path, effective_on: Date.current + 7, by: "import:prices.csv") }
    end

    test "large changes are listed; a second list for the month gets a suffix" do
      rice = Product.find_by!(sku: "SKU-90002")
      first = PriceList.call(prices_csv(rice, "40.00"), effective_on: Date.current + 3, by: "import:a.csv")
      assert_match(/changes by \d+\.\d%/, first.warnings.join)
      second = PriceList.call(prices_csv(rice, "16.50"), effective_on: Date.current + 3, by: "import:b.csv")
      assert_equal "#{first.list.reference}-B", second.list.reference
    end

    test "applying a list changes prices, adds products, audits both and reprices drafts" do
      flour = Product.find_by!(sku: "SKU-90003")
      draft = make_order(lines: 3)
      path = prices_csv(flour, "13.10", ["SKU-90778,9.40,Test Semolina,16 kg sack"])
      list = PriceList.call(path, effective_on: Date.current, by: "import:prices.csv").list
      result = PriceListApply.call(list, by: "import:prices.csv")
      assert_equal 1, result.changed
      assert_equal 1, result.added
      assert_equal 1310, flour.reload.price_cents
      added = Product.find_by!(sku: "SKU-90778")
      assert_equal "Test Semolina", added.title
      assert_equal "applied", list.reload.status
      change = audit_events_for("products", flour.id).last
      assert_equal "import:prices.csv", change.actor
      assert_equal 1310, change.changes_made["price_cents"]
      assert_equal "insert", audit_events_for("products", added.id).last.action
      assert Job.where(job_class: "RepriceOrderJob").where("arguments->>'order_id' = ?", draft.id.to_s).exists?
      assert_raises(PriceListApply::Refused) { PriceListApply.call(list, by: "import:prices.csv") }
    end

    test "a list is not applied before its date" do
      list = PriceList.call(prices_csv(Product.find_by!(sku: "SKU-90004"), "29.99"), effective_on: Date.current + 1, by: "import:p.csv").list
      assert_raises(PriceListApply::Refused) { PriceListApply.call(list, by: "import:p.csv") }
      assert_not_includes PriceListApply.due(by: "import:p.csv").map(&:list), list
    end
  end
end
