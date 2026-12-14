class CreateInvoices < ActiveRecord::Migration[7.1]
  def change
    create_table :invoices do |t|
      t.references :order, null: false, foreign_key: true, index: { unique: true }
      t.references :customer, null: false, foreign_key: true
      t.string :number, null: false
      t.string :status, null: false, default: "issued"
      t.datetime :issued_at, null: false
      t.date :due_on, null: false
      t.bigint :total_cents, null: false
      t.timestamps
    end
    add_index :invoices, :issued_at
  end
end
