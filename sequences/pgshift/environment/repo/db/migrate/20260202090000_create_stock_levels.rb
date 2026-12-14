# Stock the warehouse tracks for the products it holds (shift 0018-stock-reservations, ADR 0009). A
# submitted order reserves its lines' cases; picking releases them.
class CreateStockLevels < Shift::SafeMigration
  shift "0018-stock-reservations"
  phase :expand

  def change
    create_table :stock_levels, id: false do |t|
      t.references :product, null: false, foreign_key: true, index: { unique: true }
      t.integer :on_hand, null: false, default: 0
      t.integer :reserved, null: false, default: 0
      t.timestamps
    end
  end
end
