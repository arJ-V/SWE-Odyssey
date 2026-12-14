# Delivery slots (shift 0043-delivery-slots): each depot's van runs, by region and weekday, with the order
# cut-off for the run and how many drops a van takes. Customers' orders are booked onto the next slot whose
# cut-off they make (Deliveries::Slots).
class CreateDeliverySlots < Shift::SafeMigration
  shift "0043-delivery-slots"
  phase :expand

  def change
    create_table :delivery_slots do |t|
      t.references :depot, null: false, foreign_key: true, index: false
      t.string :region, null: false
      t.integer :weekday, null: false
      t.string :cutoff_time, null: false
      t.string :departs_time, null: false
      t.integer :capacity, null: false
      t.boolean :active, null: false, default: true
      t.timestamps
    end
    add_index :delivery_slots, %i[depot_id region weekday], unique: true
    add_index :delivery_slots, %i[region weekday], where: "active", name: "index_delivery_slots_active"
  end
end
