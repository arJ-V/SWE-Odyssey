# An invoice for one order, numbered INV-<year>-<6 digits> without gaps (ADR 0007). Once issued its
# number, dates and amount never change; a correction is a new invoice.
class Invoice < ApplicationRecord
  STATUSES = %w[issued paid void].freeze
  FIXED = %w[number order_id customer_id issued_at due_on total_cents].freeze

  belongs_to :order
  belongs_to :customer

  validates :number, presence: true, uniqueness: true, format: { with: /\AINV-\d{4}-\d{6}\z/ }
  validates :status, inclusion: { in: STATUSES }
  validates :issued_at, :due_on, presence: true
  validate :issued_fields_unchanged, on: :update

  scope :overdue, -> { where(status: "issued").where("due_on < ?", Date.current) }

  private

  def issued_fields_unchanged
    (changed & FIXED).each { |field| errors.add(field, "cannot change on an issued invoice") }
  end
end
