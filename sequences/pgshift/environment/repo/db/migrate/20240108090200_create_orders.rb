class CreateOrders < ActiveRecord::Migration[7.1]
  def change
    create_table :orders do |t|
      t.references :customer, null: false, foreign_key: true, index: false
      t.string :reference, null: false
      t.string :status, null: false, default: "draft"
      t.datetime :placed_at, null: false
      t.datetime :submitted_at
      t.bigint :total_cents, null: false, default: 0
      t.timestamps
    end
    add_index :orders, %i[customer_id reference], unique: true
    add_index :orders, %i[customer_id placed_at]
    add_index :orders, :status

    create_table :order_lines do |t|
      t.references :order, null: false, foreign_key: true
      t.references :product, null: false, foreign_key: true
      t.integer :quantity, null: false
      t.integer :unit_price_cents, null: false
      t.bigint :line_total_cents, null: false
      t.timestamps
    end
  end
end
