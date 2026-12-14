require "test_helper"
require_relative "../support/factories"

class CustomerTest < ActiveSupport::TestCase
  include Factories

  def valid_attributes
    { account_code: "ZZZ-0999", name: "Harbour Street Deli", legal_name: "Harbour Street Deli Ltd",
      email: "buying@harbourdeli.example", region: "south", status: "active", credit_limit_cents: 100_000 }
  end

  test "the factory and the seed customers are valid" do
    assert factory_customer.valid?
    assert Customer.find_by!(account_code: "ALD-0001").valid?
  end

  test "account codes are three capitals, a dash and four digits, and unique" do
    %w[TST-12 tst-1234 TSTX-1234 TST1234].each do |code|
      customer = Customer.new(valid_attributes.merge(account_code: code))
      assert_not customer.valid?, "#{code} should be refused"
      assert customer.errors.key?(:account_code)
    end
    customer = Customer.new(valid_attributes.merge(account_code: "ALD-0001"))
    assert_not customer.valid?
    assert_includes customer.errors[:account_code], "has already been taken"
  end

  test "both names are required and at most 200 characters" do
    %i[name legal_name].each do |field|
      assert_not Customer.new(valid_attributes.merge(field => "")).valid?
      assert_not Customer.new(valid_attributes.merge(field => "x" * 201)).valid?
      assert Customer.new(valid_attributes.merge(field => "x" * 200)).valid?
    end
  end

  test "an email needs an @ and no spaces" do
    ["", "orders", "orders @x.example", "a@b c"].each do |email|
      assert_not Customer.new(valid_attributes.merge(email: email)).valid?, "#{email.inspect} should be refused"
    end
  end

  test "region and status come from fixed lists" do
    Customer::REGIONS.each { |r| assert Customer.new(valid_attributes.merge(region: r)).valid? }
    Customer::STATUSES.each { |s| assert Customer.new(valid_attributes.merge(status: s)).valid? }
    assert_not Customer.new(valid_attributes.merge(region: "central")).valid?
    assert_not Customer.new(valid_attributes.merge(status: "suspended")).valid?
  end

  test "a contact phone is optional and loosely formatted" do
    ["", nil, "+44 20 7946 0000", "(0161) 496-0000"].each do |phone|
      assert Customer.new(valid_attributes.merge(contact_phone: phone)).valid?, "#{phone.inspect} should be accepted"
    end
    ["call me", "12345", "+44 20 7946 0000 ext 12"].each do |phone|
      assert_not Customer.new(valid_attributes.merge(contact_phone: phone)).valid?, "#{phone.inspect} should be refused"
    end
  end

  test "a contact name is at most 120 characters" do
    assert_not Customer.new(valid_attributes.merge(contact_name: "n" * 121)).valid?
  end

  test "a credit limit is a whole number of cents, zero or more" do
    assert Customer.new(valid_attributes.merge(credit_limit_cents: 0)).valid?
    assert_not Customer.new(valid_attributes.merge(credit_limit_cents: -1)).valid?
    assert_not Customer.new(valid_attributes.merge(credit_limit_cents: 10.5)).valid?
  end

  test "active? follows the status" do
    assert Customer.new(status: "active").active?
    assert_not Customer.new(status: "on_hold").active?
    assert_not Customer.new(status: "closed").active?
  end

  test "a customer with orders cannot be destroyed" do
    customer = factory_customer
    factory_order(customer, lines: [[factory_product, 1]])
    assert_not customer.destroy
    assert_includes customer.errors[:base].join, "orders"
  end

  test "destroying a customer without orders removes its keys and flags" do
    customer = factory_customer
    key = ApiKey.create!(customer: customer, kind: "customer", label: "test-#{customer.account_code}",
                         token_digest: Crateline::ApiAuth.digest("ck_test_#{SecureRandom.hex(8)}"))
    flag = FeatureFlag.create!(customer: customer, name: "bulk_cancel", enabled: true)
    customer.destroy!
    assert_not ApiKey.exists?(key.id)
    assert_not FeatureFlag.exists?(flag.id)
  end
end
