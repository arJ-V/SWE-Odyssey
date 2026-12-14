class InvoiceSerializer
  def self.many(invoices) = invoices.map { |i| one(i) }

  def self.one(i)
    { id: i.id, number: i.number, status: i.status, issued_at: i.issued_at, due_on: i.due_on,
      total_cents: i.total_cents, order_id: i.order_id, order_reference: i.order.reference,
      customer: CustomerSerializer.embedded(i.customer), downloaded_at: i.downloaded_at }
  end
end
