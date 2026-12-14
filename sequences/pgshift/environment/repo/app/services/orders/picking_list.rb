module Orders
  # The warehouse's picking list for an order: its lines by SKU, and the same as printable text.
  class PickingList
    def self.call(order)
      lines = order.order_lines.sort_by { |l| l.product.sku }.map do |l|
        { sku: l.product.sku, title: l.product.title, unit: l.product.unit, quantity: l.quantity }
      end
      text = ["PICKING LIST #{order.reference}", "Customer: #{order.customer.account_code} #{order.customer.name}",
              "Placed: #{order.placed_at.utc.strftime('%Y-%m-%d %H:%M')}", ""]
      text += lines.map { |l| format("%-10s %4d x %-12s %s", l[:sku], l[:quantity], l[:unit], l[:title]) }
      { order_id: order.id, reference: order.reference, customer: CustomerSerializer.embedded(order.customer),
        lines: lines, text: text.join("\n") }
    end
  end
end
