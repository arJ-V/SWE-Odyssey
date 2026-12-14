module PartnerEvents
  # Onboarding a partner: its system starts empty, so staff can send the customer's orders as they are
  # now, one event each with the order's current status, for the orders changed since a date (drafts
  # left out). Recorded in the outbox like any other event, in order of last change, and delivered after
  # whatever is already pending.
  module Backfill
    class Refused < StandardError; end

    MAX_ORDERS = 2_000

    module_function

    def call(endpoint, since:)
      raise Refused, "the endpoint is paused" unless endpoint.active?

      orders = Order.includes(:customer, order_lines: :product).where(customer_id: endpoint.customer_id, updated_at: since..)
                    .where.not(status: "draft").order(:updated_at, :id).limit(MAX_ORDERS + 1).to_a
      raise Refused, "more than #{MAX_ORDERS} orders since #{since.to_date.iso8601}; pick a later date" if orders.size > MAX_ORDERS

      Order.transaction do
        orders.filter_map { |o| Recorder.record(o, "order.#{o.status}") }
      end
    end
  end
end
