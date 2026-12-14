# Factories for tests that need records of their own beyond the development seed (db/seeds/dev/): a
# customer, a product, stock, an order with chosen lines, an invoice and a payment. Every value is
# invented here; codes come from ranges the seed does not use (TST-nnnn accounts, SKU-9nnnn products),
# and everything is rolled back with the test's transaction.
module Factories
  @sequence = 0

  def self.next_number
    @sequence += 1
  end

  # A code from `pattern` (a format with one integer) that no row of `model` has in `column` yet.
  def self.free_code(model, column, pattern, limit)
    loop do
      code = format(pattern, rand(limit))
      return code unless model.exists?(column => code)
    end
  end

  def factory_customer(**overrides)
    n = Factories.next_number
    Customer.create!({ account_code: Factories.free_code(Customer, :account_code, "TST-%04d", 10_000), name: "Test Store #{n}", legal_name: "Test Store #{n} Ltd",
                       email: "orders#{n}@teststore.example", region: Customer::REGIONS[n % 4], status: "active",
                       credit_limit_cents: 500_000 }.merge(overrides))
  end

  def factory_product(**overrides)
    n = Factories.next_number
    Product.create!({ sku: Factories.free_code(Product, :sku, "SKU-9%04d", 10_000), title: "Test line #{n}", unit: "case",
                      price_cents: 1_250, active: true }.merge(overrides))
  end

  # A stock row for `product`: the warehouse stocks it, with `on_hand` cases of which `reserved` are taken.
  def factory_stock(product, on_hand:, reserved: 0)
    StockLevel.create!(product: product, on_hand: on_hand, reserved: reserved)
  end

  # An order of `customer` with `lines`, pairs of [product, quantity], priced at today's prices.
  def factory_order(customer, lines:, status: "draft", placed_at: Time.current, reference: nil)
    order = Order.create!(customer: customer, reference: reference || "PO-F-#{SecureRandom.hex(4)}", status: status,
                          placed_at: placed_at, submitted_at: (placed_at unless status == "draft"))
    lines.each { |product, quantity| order.order_lines.create!(product: product, quantity: quantity) }
    order.order_lines.reset
    order.recalculate_total
    order.save!
    order
  end

  # An issued invoice for `order`, numbered after the year's last.
  def factory_invoice(order, issued_at: Time.current, status: "issued", terms: 30)
    Invoice.create!(order: order, customer: order.customer, status: status, issued_at: issued_at,
                    due_on: issued_at.to_date + terms, number: Invoices::Numbering.next_for(issued_at.year),
                    total_cents: order.total_cents)
  end

  def factory_payment(invoice, amount_cents:, received_on: Date.current)
    Payment.create!(customer: invoice.customer, invoice: invoice, amount_cents: amount_cents, received_on: received_on,
                    bank_reference: "BANK-T-#{SecureRandom.hex(6)}")
  end

  def reload_stock(product) = StockLevel.find_by!(product_id: product.id)
end
