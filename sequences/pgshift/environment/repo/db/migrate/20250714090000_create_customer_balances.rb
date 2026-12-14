# Credit control's balance cache (shift 0015-credit-balances, ADR 0008): one row per customer with an
# open balance, rebuilt every night by RefreshBalancesJob from issued invoices and payments. A cache, so
# no foreign key: the refresh itself drops the rows of customers who owe nothing.
class CreateCustomerBalances < Shift::SafeMigration
  shift "0015-credit-balances"
  phase :expand

  def change
    create_table :customer_balances, id: false do |t|
      t.bigint :customer_id, null: false, index: { unique: true }
      t.bigint :outstanding_cents, null: false, default: 0
      t.bigint :overdue_cents, null: false, default: 0
      t.date :oldest_due_on
      t.date :last_payment_on
      t.datetime :refreshed_at, null: false
    end
  end
end
