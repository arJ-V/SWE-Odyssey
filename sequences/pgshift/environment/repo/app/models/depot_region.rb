# Which depot serves a region, from `from_on` until `until_on` (open: still serving). Moving a region to
# another depot closes its row and opens a new one, so a past day's manifest still names the right site.
class DepotRegion < ApplicationRecord
  belongs_to :depot

  validates :region, inclusion: { in: Customer::REGIONS }
  validates :from_on, presence: true
  validate :until_after_from

  scope :current, -> { where(until_on: nil) }

  def covers?(on) = from_on <= on && (until_on.nil? || on < until_on)

  # The row serving `region` on `on`, or nil.
  def self.for(region, on: Date.current)
    where(region: region).where("from_on <= ?", on).where("until_on IS NULL OR until_on > ?", on).order(from_on: :desc).first
  end

  # Moves `region` to `depot` from `on`: closes the open row, opens a new one, in one transaction.
  def self.move!(region, to:, on:)
    transaction do
      open = current.lock.find_by(region: region)
      return open if open&.depot_id == to.id

      open&.update!(until_on: on)
      create!(depot: to, region: region, from_on: on)
    end
  end

  private

  def until_after_from
    errors.add(:until_on, "must be after from_on") if until_on && from_on && until_on <= from_on
  end
end
