module Orders
  # Brings a draft order's lines to today's prices (RepriceOrderJob, after a price list change).
  class Reprice
    def self.call(order)
      return order unless order.draft?

      Order.transaction do
        order.order_lines.includes(:product).each do |line|
          price = line.product.price_cents
          next if line.unit_price_cents == price

          line.update_columns(unit_price_cents: price, line_total_cents: price * line.quantity, updated_at: Time.current)
        end
        order.order_lines.reset
        order.update_columns(total_cents: order.order_lines.sum(&:line_total_cents), updated_at: Time.current)
      end
      order
    end
  end
end
