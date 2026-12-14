# Where a stocked product is kept: its bin ("A07-3-B": aisle 7, bay 3, level B), its place in the
# pickers' walk (`pick_sequence`), and when buying should reorder it (`reorder_level` cases or fewer
# available) and how many cases a reorder is (`reorder_cases`).
class StockBin < ApplicationRecord
  BIN = /\A[A-H]\d{2}-\d-[A-D]\z/

  belongs_to :product

  validates :bin, presence: true, format: { with: BIN, message: "must look like A07-3-B" }
  validates :pick_sequence, numericality: { only_integer: true, greater_than: 0 }
  validates :reorder_level, :reorder_cases, numericality: { only_integer: true, greater_than_or_equal_to: 0 }
  validates :product_id, uniqueness: true

  def aisle = bin[0, 3]

  # Bins of `product_ids` by product, for sorting a wave into walking order. A product without a bin is
  # walked last, by SKU.
  def self.walk_order(product_ids)
    where(product_id: product_ids).pluck(:product_id, :pick_sequence, :bin).to_h { |id, seq, bin| [id, [seq, bin]] }
  end
end
