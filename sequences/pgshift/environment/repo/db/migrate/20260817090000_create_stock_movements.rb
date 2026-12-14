# Stock movements (shift 0034-stock-movements, ADR 0009): every change to a stocked product's cases on
# hand, as a signed quantity with its cause: a delivery received, a wave picked, a count corrected, a
# return, a write-off. stock_levels stays the figure reservations read; movements say how it got there.
class CreateStockMovements < Shift::SafeMigration
  shift "0034-stock-movements"
  phase :expand

  def change
    create_table :stock_movements do |t|
      t.references :product, null: false, foreign_key: true, index: false
      t.string :kind, null: false
      t.integer :quantity, null: false
      t.string :reference
      t.references :pick_wave, foreign_key: true, index: false
      t.text :note
      t.string :recorded_by, null: false
      t.datetime :occurred_at, null: false
      t.timestamps
    end
    add_index :stock_movements, %i[product_id occurred_at]
    add_index :stock_movements, :pick_wave_id, where: "pick_wave_id IS NOT NULL"
    add_index :stock_movements, %i[kind occurred_at]
  end
end
