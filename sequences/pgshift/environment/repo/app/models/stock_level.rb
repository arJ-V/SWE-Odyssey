# Cases of a product the warehouse holds and how many submitted orders have reserved (ADR 0009).
# Only products the warehouse stocks have a row; the rest are bought in to order and never run out.
class StockLevel < ApplicationRecord
  self.primary_key = "product_id"

  belongs_to :product

  validates :on_hand, :reserved, numericality: { only_integer: true, greater_than_or_equal_to: 0 }

  def available = on_hand - reserved
end
