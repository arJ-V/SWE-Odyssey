class OrderLine < ApplicationRecord
  belongs_to :order, inverse_of: :order_lines, touch: true
  belongs_to :product

  validates :quantity, numericality: { only_integer: true, greater_than: 0, less_than_or_equal_to: 10_000 }
  validates :unit_price_cents, numericality: { only_integer: true, greater_than: 0 }

  before_validation :price_line

  private

  def price_line
    self.unit_price_cents ||= product&.price_cents
    self.line_total_cents = quantity.to_i * unit_price_cents.to_i
  end
end
