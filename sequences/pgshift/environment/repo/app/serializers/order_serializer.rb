class OrderSerializer
  # Lists leave the lines out (GET /orders/:id has them).
  def self.many(orders) = orders.map { |o| one(o, lines: false) }

  def self.one(o, lines: true)
    json = { id: o.id, reference: o.reference, status: o.status, placed_at: o.placed_at,
             submitted_at: o.submitted_at, total_cents: o.total_cents,
             customer: CustomerSerializer.embedded(o.customer), updated_at: o.updated_at }
    json[:lines] = o.order_lines.map { |l| line(l) } if lines
    json
  end

  def self.line(l)
    { id: l.id, product_id: l.product_id, sku: l.product.sku, title: l.product.title, quantity: l.quantity,
      unit_price_cents: l.unit_price_cents, line_total_cents: l.line_total_cents }
  end
end
