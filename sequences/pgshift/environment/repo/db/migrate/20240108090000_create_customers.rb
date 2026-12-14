class CreateCustomers < ActiveRecord::Migration[7.1]
  def change
    create_table :customers do |t|
      t.string :account_code, null: false
      t.string :name, null: false
      t.string :legal_name, null: false
      t.string :email, null: false
      t.string :region, null: false
      t.string :status, null: false, default: "active"
      t.timestamps
    end
    add_index :customers, :account_code, unique: true
  end
end
