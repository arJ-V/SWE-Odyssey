class ProductSerializer
  def self.many(products) = products.map { |p| one(p) }

  def self.one(p)
    { id: p.id, sku: p.sku, title: p.title, unit: p.unit, price_cents: p.price_cents, active: p.active }
  end
end
