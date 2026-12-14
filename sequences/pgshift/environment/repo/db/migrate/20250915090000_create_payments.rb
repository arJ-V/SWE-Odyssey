# Bank payments imported from the bank's daily file (shift 0016-bank-payments, ADR 0008).
class CreatePayments < Shift::SafeMigration
  shift "0016-bank-payments"
  phase :expand

  def change
    create_table :payments do |t|
      t.references :customer, null: false, foreign_key: true
      t.references :invoice, foreign_key: true
      t.bigint :amount_cents, null: false
      t.date :received_on, null: false
      t.string :bank_reference, null: false
      t.timestamps
    end
    add_index :payments, :bank_reference, unique: true
  end
end
