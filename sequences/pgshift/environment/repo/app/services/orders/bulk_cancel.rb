module Orders
  # Cancels many orders in one statement (flag bulk_cancel for customer keys). Only orders that are not
  # invoiced yet: drafts, and submitted orders still waiting for their invoice.
  class BulkCancel
    MAX = 500

    def self.call(ids:, customer_id: nil)
      ids = ids.uniq.first(MAX)
      scope = Order.where(id: ids, status: %w[draft submitted]).where.not(id: Invoice.select(:order_id))
      scope = scope.where(customer_id: customer_id) if customer_id
      cancelled = scope.pluck(:id)
      Order.transaction do
        Order.where(id: cancelled, status: "submitted").includes(:order_lines).each { |o| Warehouse::Reservations.release(o) }
        Order.where(id: cancelled).update_all(status: "cancelled", updated_at: Time.current)
      end
      cancelled
    end
  end
end
