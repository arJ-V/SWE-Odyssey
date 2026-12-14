# One order line in a pick wave: what to pick, and once picked how many cases went into the order
# (`picked_quantity`) and, when fewer than ordered, why (`short_reason`).
class WaveLine < ApplicationRecord
  SHORT_REASONS = %w[no_stock damaged not_found expired].freeze

  belongs_to :pick_wave, inverse_of: :wave_lines
  belongs_to :order
  belongs_to :order_line
  belongs_to :product

  validates :quantity, numericality: { only_integer: true, greater_than: 0 }
  validates :picked_quantity, numericality: { only_integer: true, greater_than_or_equal_to: 0 }, allow_nil: true
  validate :picked_at_most_ordered
  validates :short_reason, inclusion: { in: SHORT_REASONS }, allow_nil: true
  validates :short_reason, presence: true, if: :short?

  scope :unpicked, -> { where(picked_quantity: nil) }

  def picked? = !picked_quantity.nil?

  def short? = picked? && picked_quantity < quantity

  def short_by = picked? ? quantity - picked_quantity : 0

  private

  def picked_at_most_ordered
    return unless picked_quantity && quantity

    errors.add(:picked_quantity, "cannot be more than the #{quantity} ordered") if picked_quantity > quantity
  end
end
