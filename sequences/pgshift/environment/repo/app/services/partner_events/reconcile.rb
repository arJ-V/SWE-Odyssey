module PartnerEvents
  # Catches what the outbox missed. Some writes change an order without its callbacks (Orders::BulkCancel
  # cancels with update_all; Orders::Reprice uses update_columns), so the Recorder never sees them. Every
  # few minutes (PartnerEventsReconcileJob) this compares each recently updated order of a customer with
  # an endpoint against the status its last event told the partner, and records the missing event.
  class Reconcile
    WINDOW = 6.hours

    def self.call(since: WINDOW.ago, order_ids: nil) = new(since: since, order_ids: order_ids).call

    def initialize(since:, order_ids: nil)
      @since = since
      @order_ids = order_ids
    end

    # Returns the events recorded.
    def call
      stale.filter_map do |order|
        Order.transaction { Recorder.record(order, "order.#{order.status}") }
      end
    end

    # Orders whose last event shows another status than the order has now (drafts never need one).
    def stale
      customers = PartnerEndpoint.active.pluck(:customer_id)
      return [] if customers.empty?

      scope = Order.includes(:customer, order_lines: :product).where(customer_id: customers).where.not(status: "draft")
      scope = @order_ids ? scope.where(id: @order_ids) : scope.where(updated_at: @since..)
      orders = scope.to_a
      told = last_told(orders.map(&:id))
      orders.select { |o| told.key?(o.id) ? told[o.id] != o.status : true }
    end

    private

    # The status each order's last event carried, by order id.
    def last_told(ids)
      return {} if ids.empty?

      OrderEvent.where(order_id: ids).select("DISTINCT ON (order_id) order_id, payload")
                .order(:order_id, id: :desc)
                .to_h { |e| [e.order_id, e.payload.dig("order", "status")] }
    end
  end
end
