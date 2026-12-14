# The shift ledger (ADR 0002), ahead of the first release under Shift::SafeMigration.
class CreateShiftLedger < ActiveRecord::Migration[7.1]
  def change
    create_table :shift_ledger, primary_key: %i[version step] do |t|
      t.string :version, null: false
      t.integer :step, null: false
      t.string :shift, null: false
      t.string :phase, null: false
      t.text :op, null: false
      t.string :state, null: false
      t.string :runner, null: false
      t.integer :attempts, null: false, default: 0
      t.text :error
      t.datetime :started_at, null: false
      t.datetime :finished_at
    end
  end
end
