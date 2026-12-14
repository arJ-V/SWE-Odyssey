module Api
  module V1
    module Staff
      # The partner outbox seen from support: events by state, endpoint, customer or order, one event with
      # its payload and attempts, and sending events again (PartnerEvents::Redeliver).
      class OrderEventsController < BaseController
        # GET /staff/order_events?state=&partner_endpoint_id=&customer_id=&order_id=&since=
        def index
          scope = OrderEvent.order(id: :desc)
          if params[:state].present?
            unless OrderEvent::STATES.include?(params[:state])
              Crateline::Errors.raise!(:bad_request, "state must be one of #{OrderEvent::STATES.join(', ')}", fields: { "state" => ["is not known"] })
            end
            scope = scope.where(state: params[:state])
          end
          %i[partner_endpoint_id customer_id order_id].each do |column|
            scope = scope.where(column => params[column]) if params[column].present?
          end
          scope = scope.where(created_at: time_param(:since)..) if params[:since].present?
          events, meta = paginate(scope)
          render_data(events.map(&:as_staff_json), meta: meta)
        end

        # GET /staff/order_events/:id
        def show
          event = OrderEvent.find(params[:id])
          render_data(event.as_staff_json.merge(envelope: event.envelope,
                                                deliveries: event.partner_deliveries.order(:attempt).map(&:as_staff_json)))
        end

        # POST /staff/order_events/:id/redeliver
        def redeliver
          event = PartnerEvents::Redeliver.event!(OrderEvent.find(params[:id]))
          render_data(event.as_staff_json)
        rescue PartnerEvents::Redeliver::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # POST /staff/partner_endpoints/:id/redeliver {"from", "to", "delivered": true}
        def redeliver_range
          endpoint = PartnerEndpoint.find(params[:id])
          from = time_param(:from) || Crateline::Errors.raise!(:bad_request, "from is required", fields: { "from" => ["is required"] })
          to = time_param(:to) || Time.current
          count = PartnerEvents::Redeliver.range!(endpoint, from..to, delivered: ActiveModel::Type::Boolean.new.cast(params[:delivered]))
          render_data({ partner_endpoint_id: endpoint.id, requeued: count })
        rescue PartnerEvents::Redeliver::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end
      end
    end
  end
end
