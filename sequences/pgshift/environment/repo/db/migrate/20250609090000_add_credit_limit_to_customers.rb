class AddCreditLimitToCustomers < Shift::SafeMigration
  shift "0014-credit-limits"
  phase :expand

  def change
    add_column :customers, :credit_limit_cents, :bigint, null: false, default: 0
  end
end
