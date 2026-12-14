# Credit holds as records (shift 0029-credit-holds, ADR 0008): who stopped a customer's supply, why, and
# who lifted it. customers.status stays the switch every reader looks at (`on_hold`); a hold row says
# why it is set. At most one open hold per customer.
class CreateCreditHolds < Shift::SafeMigration
  shift "0029-credit-holds"
  phase :expand

  def change
    create_table :credit_holds do |t|
      t.references :customer, null: false, foreign_key: true, index: false
      t.string :reason, null: false
      t.text :note
      t.datetime :placed_at, null: false
      t.string :placed_by, null: false
      t.date :review_on
      t.datetime :released_at
      t.string :released_by
      t.text :release_note
      t.timestamps
    end
    add_index :credit_holds, :customer_id, unique: true, where: "released_at IS NULL", name: "index_credit_holds_open"
    add_index :credit_holds, %i[customer_id placed_at], name: "index_credit_holds_on_customer_and_placed_at"
  end
end
