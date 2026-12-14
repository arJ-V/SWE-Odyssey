# A van run (shift 0043-delivery-slots): a depot's run to one region on one weekday, leaving at
# `departs_time`, taking at most `capacity` drops. The cut-off is `cutoff_time` on the day before the run:
# runs leave early in the morning, so an order makes Tuesday's run if it is submitted by Monday's cut-off.
class DeliverySlot < ApplicationRecord
  TIME = /\A([01]\d|2[0-3]):[0-5]\d\z/
  DAYS = %w[Sunday Monday Tuesday Wednesday Thursday Friday Saturday].freeze

  belongs_to :depot
  has_many :slot_bookings, dependent: :restrict_with_error

  validates :region, inclusion: { in: Customer::REGIONS }
  validates :weekday, inclusion: { in: 0..6 }
  validates :cutoff_time, :departs_time, format: { with: TIME, message: "must be HH:MM" }
  validates :capacity, numericality: { only_integer: true, greater_than: 0 }
  validates :weekday, uniqueness: { scope: %i[depot_id region] }

  scope :active, -> { where(active: true) }

  def day_name = DAYS[weekday]
  def label = "#{depot.code} #{region} #{day_name} #{departs_time}"

  # The latest time an order can be submitted for this run on `day`.
  def cutoff_on(day) = Time.zone.parse("#{day - 1} #{cutoff_time}")

  def departs_on(day) = Time.zone.parse("#{day} #{departs_time}")

  def booked_on(day) = slot_bookings.live.where(deliver_on: day).count

  def full_on?(day) = booked_on(day) >= capacity
end
