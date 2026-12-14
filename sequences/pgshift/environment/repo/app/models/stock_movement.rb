# A change to a stocked product's cases on hand (ADR 0009), signed: a delivery in is positive, a pick out
# negative. Written only by Warehouse::StockLedger, which moves stock_levels in the same transaction.
# Warehouse bookkeeping, not part of the audit trail; `recorded_by` names who or what made it.
#
#   receipt    a supplier's delivery booked in (reference: the delivery note)
#   pick       cases picked into orders by a wave (pick_wave_id)
#   return     cases a store sent back in good condition
#   write_off  damaged or out-of-date cases taken out of stock
#   count      a stock count's correction (stock_file_id: the count's file)
#   adjust     a supervisor's correction by hand (note says why)
class StockMovement < ApplicationRecord
  KINDS = %w[receipt pick return write_off count adjust].freeze
  INBOUND = %w[receipt return].freeze
  OUTBOUND = %w[pick write_off].freeze

  belongs_to :product
  belongs_to :pick_wave, optional: true
  belongs_to :stock_file, optional: true

  validates :kind, inclusion: { in: KINDS }
  validates :quantity, numericality: { only_integer: true, other_than: 0 }
  validates :recorded_by, :occurred_at, presence: true
  validates :note, length: { maximum: 1000 }
  validate :sign_follows_kind

  scope :for_product, ->(product_id) { where(product_id: product_id) }
  scope :between, ->(from, to) { where(occurred_at: from...to) }
  scope :latest_first, -> { order(occurred_at: :desc, id: :desc) }

  def as_staff_json
    { id: id, product_id: product_id, kind: kind, quantity: quantity, reference: reference, pick_wave_id: pick_wave_id,
      stock_file_id: stock_file_id, note: note, recorded_by: recorded_by, occurred_at: occurred_at }
  end

  private

  def sign_follows_kind
    return unless quantity

    errors.add(:quantity, "must be positive for a #{kind}") if INBOUND.include?(kind) && quantity.negative?
    errors.add(:quantity, "must be negative for a #{kind}") if OUTBOUND.include?(kind) && quantity.positive?
  end
end
