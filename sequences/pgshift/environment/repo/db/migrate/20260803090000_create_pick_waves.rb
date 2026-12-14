# Pick waves (shift 0033-pick-waves, ADR 0009): the warehouse picks submitted orders in waves, one region's
# orders up to a cut-off at a time, from one printed wave sheet. A wave line is one order line to pick;
# an order line is in at most one wave.
class CreatePickWaves < Shift::SafeMigration
  shift "0033-pick-waves"
  phase :expand

  def change
    create_table :pick_waves do |t|
      t.string :reference, null: false
      t.string :region, null: false
      t.string :status, null: false, default: "planned"
      t.date :pick_on, null: false
      t.datetime :cutoff_at, null: false
      t.integer :orders_count, null: false, default: 0
      t.integer :lines_count, null: false, default: 0
      t.integer :cases_count, null: false, default: 0
      t.string :planned_by, null: false
      t.datetime :released_at
      t.string :released_by
      t.datetime :picked_at
      t.string :picked_by
      t.datetime :dispatched_at
      t.string :dispatched_by
      t.timestamps
    end
    add_index :pick_waves, :reference, unique: true
    add_index :pick_waves, %i[pick_on region]
    add_index :pick_waves, :status, where: "status IN ('planned', 'released', 'picked')", name: "index_pick_waves_open"

    create_table :wave_lines do |t|
      t.references :pick_wave, null: false, foreign_key: true, index: false
      t.references :order, null: false, foreign_key: true
      t.references :order_line, null: false, foreign_key: true, index: { unique: true }
      t.references :product, null: false, foreign_key: true, index: false
      t.integer :quantity, null: false
      t.integer :picked_quantity
      t.string :short_reason
      t.timestamps
    end
    add_index :wave_lines, %i[pick_wave_id order_id]
  end
end
