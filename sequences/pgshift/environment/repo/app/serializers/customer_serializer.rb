class CustomerSerializer
  def self.many(customers) = customers.map { |c| one(c) }

  def self.one(c)
    { id: c.id, account_code: c.account_code, name: c.name, legal_name: c.legal_name, email: c.email,
      region: c.region, contact_name: c.contact_name, contact_phone: c.contact_phone, status: c.status, credit_limit_cents: c.credit_limit_cents,
      created_at: c.created_at, updated_at: c.updated_at }
  end

  # How orders and invoices show their customer.
  def self.embedded(c) = { id: c.id, account_code: c.account_code, name: c.name }
end
