module PartnerEvents
  # Writes order events into the outbox (OrderEvent), in the transaction that changes the order, for
  # customers with an active endpoint that takes the event's type. Hooked to every Order save by
  # config/initializers/partner_events.rb; writes that skip callbacks (Orders::BulkCancel's update_all,
  # Orders::Reprice's update_columns) are caught later by PartnerEvents::Reconcile.
  #
  # Which save makes which event:
  #
  #   created                         order.created
  #   status changed to S             order.S (submitted, picking, shipped, cancelled)
  #   reference or total changed      order.updated, once the order is past draft
  module Recorder
    TRACKED = %w[reference total_cents].freeze

    module_function

    # The Order callback (after_save, so inside the order's transaction).
    def after_save(order)
      type = event_type_for(order)
      record(order, type) if type
    end

    def event_type_for(order)
      if order.previously_new_record?
        "order.created"
      elsif order.saved_change_to_status?
        "order.#{order.status}" unless order.status == "draft"
      elsif !order.draft? && TRACKED.any? { |c| order.saved_changes.key?(c) }
        "order.updated"
      end
    end

    # Records `type` for `order` if its customer's endpoint takes it; returns the event or nil.
    def record(order, type, at: Time.current)
      endpoint = PartnerEndpoint.taking(order.customer_id, type)
      return nil unless endpoint

      OrderEvent.create!(order: order, customer_id: order.customer_id, partner_endpoint: endpoint, event_type: type,
                         payload: Payload.order(order), state: "pending", next_attempt_at: at)
    end
  end
end
