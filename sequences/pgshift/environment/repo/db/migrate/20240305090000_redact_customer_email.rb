# Customers' email addresses stay out of the audit trail (privacy review, March 2024).
class RedactCustomerEmail < ActiveRecord::Migration[7.1]
  def up
    execute "COMMENT ON COLUMN customers.email IS 'audit:redact'"
  end

  def down
    execute "COMMENT ON COLUMN customers.email IS NULL"
  end
end
