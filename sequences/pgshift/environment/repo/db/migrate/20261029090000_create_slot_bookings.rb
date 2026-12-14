# Slot bookings (shift 0044-slot-bookings): which van run and day a submitted order goes out on. One booking
# per order; a cancelled booking is kept (`cancelled_at`) and the order rebooked, so the drivers' sheets of a
# past day still read the same.
class CreateSlotBookings < Shift::SafeMigration
  shift "0044-slot-bookings"
  phase :expand

  def change
    create_table :slot_bookings do |t|
      t.references :order, null: false, foreign_key: true, index: false
      t.references :delivery_slot, null: false, foreign_key: true, index: false
      t.date :deliver_on, null: false
      t.string :booked_by, null: false
      t.datetime :cancelled_at
      t.string :cancelled_by
      t.timestamps
    end
    add_index :slot_bookings, :order_id, unique: true, where: "cancelled_at IS NULL", name: "index_slot_bookings_one_live_per_order"
  end
end
