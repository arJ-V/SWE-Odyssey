# Dunning letters (shift 0030-dunning-letters, ADR 0008): the letters credit control sends a customer
# about its unpaid invoices, one row per letter, with the figures it printed. The weekly run
# (DunningLettersJob) picks the stage from the oldest overdue invoice and the letters sent before.
class CreateDunningLetters < Shift::SafeMigration
  shift "0030-dunning-letters"
  phase :expand

  def change
    create_table :dunning_letters do |t|
      t.references :customer, null: false, foreign_key: true, index: false
      t.string :stage, null: false
      t.date :sent_on, null: false
      t.bigint :overdue_cents, null: false
      t.bigint :outstanding_cents, null: false
      t.date :oldest_due_on
      t.string :invoice_numbers, array: true, null: false, default: []
      t.string :sent_by, null: false
      t.datetime :printed_at
      t.timestamps
    end
    add_index :dunning_letters, %i[customer_id sent_on stage], unique: true, name: "index_dunning_letters_once_a_day"
    add_index :dunning_letters, :sent_on
  end
end
