module Api
  module V1
    # A partner's own order events, for catching up after an outage without asking support: the events
    # recorded for the key's customer after a cursor (the last event id it has), oldest first, as the
    # feed would have delivered them. Customer keys only; staff use /staff/order_events.
    class PartnerEventsController < BaseController
      PER_MAX = 200

      # GET /partner_events?after=<event id>&limit=100&type=order.shipped
      def index
        Crateline::Errors.raise!(:forbidden, "partner events are read with the customer's own key") if staff?
        endpoint = PartnerEndpoint.find_by(customer_id: current_key.customer_id)
        Crateline::Errors.raise!(:not_found, "no partner endpoint is registered for this customer") unless endpoint

        after = params.fetch(:after, 0).to_s.delete_prefix("evt_").to_i
        limit = params.fetch(:limit, 100).to_i.clamp(1, PER_MAX)
        scope = OrderEvent.where(customer_id: current_key.customer_id).where("id > ?", after).order(:id)
        scope = scope.where(event_type: params[:type]) if params[:type].present?
        events = scope.limit(limit + 1).to_a
        more = events.size > limit
        events = events.first(limit)
        render_data(events.map(&:envelope),
                    meta: { after: after, next_after: events.last&.id || after, more: more, endpoint_active: endpoint.active })
      end
    end
  end
end
