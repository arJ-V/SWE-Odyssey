# A site the vans leave from (shift 0042-depots). Not audited: depots change a few times a year, by the
# operations team, and the change is a release note, not a business record.
class Depot < ApplicationRecord
  CODE = /\A[A-Z]{3,5}\z/

  has_many :depot_regions, -> { order(:from_on) }, dependent: :restrict_with_error, inverse_of: :depot
  has_many :delivery_slots, -> { order(:region, :weekday, :departs_time) }, dependent: :restrict_with_error, inverse_of: :depot

  validates :code, presence: true, uniqueness: true, format: { with: CODE, message: "must be 3 to 5 capital letters" }
  validates :name, :address, :postcode, presence: true

  scope :active, -> { where(active: true) }

  # Regions this depot serves on `on`.
  def regions(on: Date.current) = depot_regions.select { |r| r.covers?(on) }.map(&:region)
end
