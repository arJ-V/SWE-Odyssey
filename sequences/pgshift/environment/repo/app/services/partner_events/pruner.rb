module PartnerEvents
  # Retention of the outbox (queued nightly by the scheduler, `bin/rails partner_events:prune`): delivered
  # events are kept KEEP_DELIVERED and their attempts KEEP_ATTEMPTS, long enough for support to answer
  # "did you send it"; dead events stay until staff send them again or the endpoint is removed. Deletes
  # in batches, each its own short transaction.
  module Pruner
    KEEP_DELIVERED = 90.days
    KEEP_ATTEMPTS = 30.days
    BATCH = 5_000

    module_function

    def call(now: Time.current)
      deliveries = batches(PartnerDelivery.where(attempted_at: ...(now - KEEP_ATTEMPTS)))
      old = OrderEvent.where(state: "delivered", delivered_at: ...(now - KEEP_DELIVERED))
      deliveries += batches(PartnerDelivery.where(order_event_id: old.select(:id)))
      { events: batches(old), deliveries: deliveries }
    end

    def batches(scope)
      total = 0
      loop do
        ids = scope.limit(BATCH).pluck(:id)
        break if ids.empty?

        total += scope.klass.where(id: ids).delete_all
      end
      total
    end
  end
end
