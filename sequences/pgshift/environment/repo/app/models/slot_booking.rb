# An order's van run and day (shift 0044-slot-bookings). Not audited: the order's own status changes are,
# and a booking is the warehouse's plan for it. A cancelled booking stays, so a past manifest is unchanged.
class SlotBooking < ApplicationRecord
  belongs_to :order
  belongs_to :delivery_slot

  validates :deliver_on, :booked_by, presence: true
  validate :on_the_slots_weekday
  validate :cancellation_has_actor

  scope :live, -> { where(cancelled_at: nil) }

  def live? = cancelled_at.nil?

  def cancel!(by:, at: Time.current)
    update!(cancelled_at: at, cancelled_by: by)
  end

  private

  def on_the_slots_weekday
    return unless deliver_on && delivery_slot

    errors.add(:deliver_on, "is a #{deliver_on.strftime('%A')}, not the slot's #{delivery_slot.day_name}") unless deliver_on.wday == delivery_slot.weekday
  end

  def cancellation_has_actor
    errors.add(:cancelled_by, "can't be blank when cancelled") if cancelled_at && cancelled_by.blank?
  end
end
