# `bin/shiftctl test`: against crateline_test (config/database.yml, `test`), a database built by the
# migrations alone; every test runs in a transaction that is rolled back. The development customers,
# products and keys (db/seeds/dev/, dev_keys.yml) are loaded once into an empty test database.
ENV["RAILS_ENV"] ||= "test"
require_relative "../config/environment"
require "rails/test_help"
Rails.application.load_tasks
Crateline::DevSeed.new.call unless Customer.exists?

module ActiveSupport
  class TestCase
    self.use_transactional_tests = true

    def staff_token = "sk_ops_dev"

    def customer_token = "ck_alder_dev"

    # A customer's order with `lines` lines, submitted and invoiced when `invoiced`.
    def make_order(account_code: "ALD-0001", status: "draft", lines: 1, invoiced: false, issued_at: Time.current)
      customer = Customer.find_by!(account_code: account_code)
      order = Order.create!(customer: customer, reference: "PO-T-#{SecureRandom.hex(4)}", status: status,
                            placed_at: issued_at, submitted_at: (issued_at unless status == "draft"))
      Product.order(:id).first(lines).each { |p| order.order_lines.create!(product: p, quantity: 2) }
      order.order_lines.reset
      order.recalculate_total
      order.save!
      return order unless invoiced

      Invoice.create!(order: order, customer: customer, status: "issued", issued_at: issued_at, due_on: issued_at.to_date + 30,
                      number: Invoices::Numbering.next_for(issued_at.year), total_cents: order.total_cents)
      order
    end
  end
end
