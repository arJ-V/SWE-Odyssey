# One line of a price list: a SKU and its new price. `product_id` is empty for a product the list adds
# (title and unit given); `previous_cents` is the product's price when the list was imported.
class PriceListItem < ApplicationRecord
  belongs_to :price_list, inverse_of: :items
  belongs_to :product, optional: true

  validates :sku, presence: true, format: { with: /\ASKU-\d{5}\z/ }, uniqueness: { scope: :price_list_id }
  validates :price_cents, numericality: { only_integer: true, greater_than: 0 }
  validates :title, :unit, presence: true, unless: :product_id

  def new_product? = product_id.nil?

  # The change in percent from the previous price (nil for a new product).
  def change_percent
    return nil if new_product? || previous_cents.to_i.zero?

    ((price_cents - previous_cents) * 100.0 / previous_cents).round(1)
  end

  def as_staff_json
    { sku: sku, product_id: product_id, title: title, unit: unit, price_cents: price_cents,
      previous_cents: previous_cents, change_percent: change_percent }
  end
end
