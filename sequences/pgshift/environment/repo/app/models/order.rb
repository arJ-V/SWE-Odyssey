# A customer's order. Draft until submitted; then the warehouse picks and ships it. `reference` is the
# customer's own purchase order number.
class Order < ApplicationRecord
  STATUSES = %w[draft submitted picking shipped cancelled].freeze

  belongs_to :customer
  has_many :order_lines, -> { order(:id) }, dependent: :destroy, inverse_of: :order
  has_one :invoice, dependent: :restrict_with_error

  validates :reference, presence: true, length: { maximum: 40 }, uniqueness: { scope: :customer_id }
  validates :status, inclusion: { in: STATUSES }
  validates :placed_at, presence: true
  validate :reference_kept_once_invoiced, on: :update

  scope :for_customer, ->(customer_id) { where(customer_id: customer_id) }

  def draft? = status == "draft"

  def recalculate_total
    self.total_cents = order_lines.sum(&:line_total_cents)
  end

  private

  # An issued invoice and the order it bills never change (ADR 0007).
  def reference_kept_once_invoiced
    errors.add(:reference, "cannot change once the order is invoiced") if reference_changed? && invoice.present?
  end
end
