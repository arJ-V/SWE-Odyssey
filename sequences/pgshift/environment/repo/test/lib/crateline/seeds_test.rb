require "test_helper"

module Crateline
  # The development seed (db/seeds/dev/, db/seeds/dev_keys.yml) that `shiftctl test --setup` loads into
  # an empty crateline_test, and the key seeding `shiftctl deploy --component seed` runs everywhere.
  class SeedsTest < ActiveSupport::TestCase
    def seed_file(name) = YAML.load_file(Rails.root.join("db/seeds/dev/#{name}.yml")).fetch(name)
    def dev_keys = YAML.load_file(Rails.root.join("db/seeds/dev_keys.yml")).fetch("keys")

    test "every seed customer and product is in crateline_test and valid" do
      seed_file("customers").each do |c|
        customer = Customer.find_by(account_code: c["account_code"])
        assert customer, "#{c['account_code']} should be seeded"
        assert customer.valid?, customer.errors.full_messages.to_sentence
      end
      seed_file("products").each do |p|
        product = Product.find_by(sku: p["sku"])
        assert product, "#{p['sku']} should be seeded"
        assert product.active?
        assert product.valid?, product.errors.full_messages.to_sentence
      end
    end

    test "seed customers use invented .example addresses" do
      seed_file("customers").each { |c| assert_match(/@[a-z]+\.example\z/, c["email"]) }
    end

    test "each development key has a known kind and its customer, and a prefix that matches" do
      dev_keys.each do |k|
        assert_includes ApiKey::KINDS, k["kind"]
        prefix = k["kind"] == "staff" ? "sk_" : "ck_"
        assert k["token"].start_with?(prefix), "#{k['label']}: #{k['token']} should start with #{prefix}"
        next if k["kind"] == "staff"

        assert Customer.exists?(account_code: k["customer"]), "#{k['label']}: no customer #{k['customer']}"
      end
    end

    test "the dev seed refuses a database that has customers" do
      assert Customer.exists?
      error = assert_raises(SystemExit) { capture_io { DevSeed.new.call } }
      assert_equal 1, error.status
    end

    test "staging keys skip a key whose customer is missing" do
      Customer.find_by!(account_code: "DUN-0004").tap do |c|
        ApiKey.where(customer_id: c.id).delete_all
        FeatureFlag.where(customer_id: c.id).delete_all
        c.update_columns(account_code: "DUN-9999")
      end
      out, = capture_io { StagingKeys.new.call }
      assert_match(/1 skipped \(no such customer\)/, out)
      assert_not ApiKey.exists?(label: "dunmore-dev")
    end
  end
end
