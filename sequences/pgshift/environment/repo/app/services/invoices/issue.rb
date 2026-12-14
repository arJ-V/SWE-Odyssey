module Invoices
  # Issues the invoice of a submitted order (IssueInvoiceJob). Numbers are gapless per year, so the
  # number is taken and the invoice saved under the numbering lock (ADR 0007). Customers on hold are
  # invoiced when credit control lifts the hold. An order cancelled while its job waited (bulk cancel takes
  # submitted orders not yet invoiced) is never invoiced.
  class Issue
    TERMS_DAYS = 30

    def self.call(order)
      return order.invoice if order.invoice
      return nil if order.status == "cancelled"
      return nil unless order.customer.active?

      Crateline::Locks.with_lock("invoice-numbering") do
        Invoice.transaction do
          now = Time.current
          Invoice.create!(order: order, customer: order.customer, number: Numbering.next_for(now.year),
                          status: "issued", issued_at: now, due_on: now.to_date + TERMS_DAYS,
                          total_cents: order.total_cents)
        end
      end
    end
  end
end
