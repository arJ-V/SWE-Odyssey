module StaffConsole
  # Orders the desk takes on the phone: a draft for the customer with its lines (by SKU), in one
  # transaction, then submitted as the customer's own submit would be (Orders::Submit: reservations,
  # invoicing). The order and its lines are ordinary saves, so the audit trail and the partner feed see
  # them as they see the customer's own.
  module PhoneOrders
    class Refused < StandardError
      attr_reader :fields

      def initialize(message, fields = {})
        super(message)
        @fields = fields
      end
    end

    MAX_LINES = 200

    module_function

    # lines: [{sku:, quantity:}, ...]
    def place!(customer, reference:, lines:, submit: false)
      raise Refused.new("#{customer.account_code} is #{customer.status}", "customer_id" => ["is #{customer.status}"]) unless customer.active?
      raise Refused.new("an order needs at least one line", "lines" => ["can't be empty"]) if lines.blank?
      raise Refused.new("at most #{MAX_LINES} lines", "lines" => ["are too many"]) if lines.size > MAX_LINES

      products = products_for(lines)
      order = Order.transaction do
        o = Order.create!(customer: customer, reference: reference, status: "draft", placed_at: Time.current)
        lines.each { |l| o.order_lines.create!(product: products.fetch(l[:sku].to_s.upcase), quantity: l[:quantity].to_i) }
        o.order_lines.reset
        o.recalculate_total
        o.save!
        o
      end
      submit ? Orders::Submit.call(order) : order
    end

    def products_for(lines)
      skus = lines.map { |l| l[:sku].to_s.upcase }
      products = Product.where(sku: skus, active: true).index_by(&:sku)
      missing = skus.uniq - products.keys
      raise Refused.new("unknown or retired SKU(s): #{missing.join(', ')}", "lines" => missing.map { |s| "#{s} is not sold" }) if missing.any?

      products
    end
  end
end
