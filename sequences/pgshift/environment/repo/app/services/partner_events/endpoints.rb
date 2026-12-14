module PartnerEvents
  # Registering, changing and removing a customer's endpoint (the staff console). The secret is shown
  # once, when it is made or rotated, and never again.
  module Endpoints
    class Refused < StandardError; end

    module_function

    def register!(customer, url:, event_types: [], by:)
      raise Refused, "#{customer.account_code} already has an endpoint" if PartnerEndpoint.exists?(customer_id: customer.id)
      raise Refused, "#{customer.account_code} is closed" if customer.status == "closed"

      PartnerEndpoint.create!(customer: customer, url: url, event_types: Array(event_types), secret: PartnerEndpoint.new_secret,
                              created_by: by)
    end

    # Removing an endpoint gives up its pending events (they stay, dead, for the log).
    def remove!(endpoint)
      PartnerEndpoint.transaction do
        endpoint.order_events.pending.update_all(state: "dead", last_error: "endpoint removed", claimed_by: nil,
                                                 claimed_until: nil, updated_at: Time.current)
        endpoint.update!(active: false, paused_reason: "removed by staff")
      end
    end

    # Pending events, failures in the last day, and when the last delivery got through.
    def health(endpoint)
      deliveries = endpoint.partner_deliveries
      { pending: endpoint.order_events.pending.count, dead: endpoint.order_events.dead.count,
        failures_24h: deliveries.where(attempted_at: 24.hours.ago..).where("response_status IS NULL OR response_status NOT BETWEEN 200 AND 299").count,
        last_success_at: deliveries.where(response_status: 200..299).maximum(:attempted_at),
        oldest_pending_at: endpoint.order_events.pending.minimum(:created_at) }
    end
  end
end
