# Slot capacity (shift 0047-slot-capacity): Deliveries::Slots counts a slot's live bookings for a day
# before booking another drop onto it. Built concurrently: bookings are written on every submit.
class IndexLiveSlotBookings < Shift::SafeMigration
  shift "0047-slot-capacity"
  phase :expand
  disable_ddl_transaction!

  def up
    add_index_concurrently :slot_bookings, %i[delivery_slot_id deliver_on], name: "index_slot_bookings_live", where: "cancelled_at IS NULL"
  end
end
