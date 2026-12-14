# A price file from the buying team (Imports::PriceList): new prices for some products and the products
# that are new, effective from a date. A draft until it is applied (Imports::PriceListApply); applied
# lists never change. Each file is imported once (source_digest).
class PriceList < ApplicationRecord
  STATUSES = %w[draft applied withdrawn].freeze
  REFERENCE = /\APL-\d{4}-\d{2}(-[A-Z0-9]+)?\z/

  has_many :items, -> { order(:sku) }, class_name: "PriceListItem", dependent: :delete_all, inverse_of: :price_list

  validates :reference, presence: true, uniqueness: true, format: { with: REFERENCE }
  validates :status, inclusion: { in: STATUSES }
  validates :effective_on, :source_file, :uploaded_by, presence: true
  validates :source_digest, presence: true, uniqueness: true
  validates :applied_at, :applied_by, presence: true, if: :applied?
  validate :applied_lists_unchanged, on: :update

  scope :drafts, -> { where(status: "draft") }
  scope :due, ->(on = Date.current) { drafts.where(effective_on: ..on) }

  def self.reference_for(date, suffix = nil) = ["PL-#{date.strftime('%Y-%m')}", suffix].compact.join("-")

  def draft? = status == "draft"
  def applied? = status == "applied"

  def changes_count = items.count { |i| i.product_id && i.price_cents != i.previous_cents }

  def as_staff_json(with_items: false)
    json = { id: id, reference: reference, effective_on: effective_on.iso8601, status: status, source_file: source_file,
             items_count: items_count, new_products_count: new_products_count, uploaded_by: uploaded_by,
             applied_at: applied_at, applied_by: applied_by }
    json[:items] = items.map(&:as_staff_json) if with_items
    json
  end

  private

  def applied_lists_unchanged
    return unless status_was == "applied"

    (changed - %w[updated_at]).each { |field| errors.add(field, "cannot change on an applied price list") }
  end
end
