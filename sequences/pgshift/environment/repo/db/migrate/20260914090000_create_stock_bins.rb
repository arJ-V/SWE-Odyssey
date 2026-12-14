# Where each stocked product lives in the warehouse (shift 0035-stock-bins): its bin (aisle, bay, level,
# as "A07-3-B"), the order pickers walk (pick_sequence), and the cases below which buying reorders.
# Wave sheets list lines in walking order; the replenishment list compares stock with reorder_level.
class CreateStockBins < Shift::SafeMigration
  shift "0035-stock-bins"
  phase :expand

  def change
    create_table :stock_bins do |t|
      t.references :product, null: false, foreign_key: true, index: { unique: true }
      t.string :bin, null: false
      t.integer :pick_sequence, null: false
      t.integer :reorder_level, null: false, default: 0
      t.integer :reorder_cases, null: false, default: 0
      t.timestamps
    end
    add_index :stock_bins, :bin
  end
end
