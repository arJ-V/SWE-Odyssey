# The person the warehouse and credit control call about a customer's orders (shift 0013-customer-contacts).
class AddContactsToCustomers < Shift::SafeMigration
  shift "0013-customer-contacts"
  phase :expand

  def change
    add_column :customers, :contact_name, :string
    add_column :customers, :contact_phone, :string
  end
end
