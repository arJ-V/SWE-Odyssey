# Credit control's balance cache (ADR 0008): what a customer owes on issued invoices, net of payments,
# as of the last nightly refresh (RefreshBalancesJob). A customer without a row owes nothing.
class CustomerBalance < ApplicationRecord
  self.primary_key = "customer_id"

  belongs_to :customer

  # The cached balance of `customer`, or a zero balance when it has no row.
  def self.for(customer)
    find_by(customer_id: customer.id) || new(customer: customer, outstanding_cents: 0, overdue_cents: 0)
  end

  def as_credit_json
    { outstanding_cents: outstanding_cents, overdue_cents: overdue_cents, oldest_due_on: oldest_due_on&.iso8601,
      last_payment_on: last_payment_on&.iso8601, refreshed_at: refreshed_at }
  end
end
