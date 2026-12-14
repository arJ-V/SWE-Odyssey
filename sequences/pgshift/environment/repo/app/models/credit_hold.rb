# Why a customer is on hold (ADR 0008): one row per hold, open until credit control lifts it. The switch
# every reader looks at is customers.status (`on_hold`); Credit::Holds changes the two together. A
# customer has at most one open hold (index_credit_holds_open).
#
#   overdue     invoices long past their due date
#   over_limit  the balance is over the credit limit
#   dispute     the customer disputes invoices; dunning stops while it is open
#   manual      credit control's own judgement (the note says why)
#   erp         the customer is "on stop" in the ERP (Imports::ErpCustomers)
#   legacy      on hold before holds were recorded (shift 0029)
class CreditHold < ApplicationRecord
  REASONS = %w[overdue over_limit dispute manual erp legacy].freeze
  # Reasons the nightly review may lift by itself once the figures allow it (Credit::HoldReview).
  SELF_CLEARING = %w[over_limit].freeze

  belongs_to :customer

  validates :reason, inclusion: { in: REASONS }
  validates :placed_at, :placed_by, presence: true
  validates :note, :release_note, length: { maximum: 2000 }
  validates :released_by, presence: true, if: :released_at
  validate :reviewed_after_placing

  scope :current, -> { where(released_at: nil) }
  scope :lifted, -> { where.not(released_at: nil) }
  scope :due_for_review, ->(on = Date.current) { current.where(review_on: ..on) }
  scope :for_customer, ->(customer_id) { where(customer_id: customer_id) }

  def current? = released_at.nil?

  def self_clearing? = SELF_CLEARING.include?(reason)

  def days_on_hold(at = Time.current) = ((released_at || at) - placed_at).div(86_400)

  def as_staff_json
    { id: id, customer_id: customer_id, account_code: customer.account_code, reason: reason, note: note,
      placed_at: placed_at, placed_by: placed_by, review_on: review_on&.iso8601, released_at: released_at,
      released_by: released_by, release_note: release_note, days_on_hold: days_on_hold }
  end

  private

  def reviewed_after_placing
    return unless review_on && placed_at

    errors.add(:review_on, "must be after the hold is placed") if review_on < placed_at.to_date
  end
end
