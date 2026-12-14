module Api
  module V1
    module Staff
      # Partners' endpoints for order events (PartnerEvents::Endpoints): the list with their health,
      # registering one for a customer, changing it, rotating its secret, pausing and resuming, removing.
      class PartnerEndpointsController < BaseController
        # GET /staff/partner_endpoints?failing=true&active=
        def index
          scope = PartnerEndpoint.includes(:customer).order(:id)
          scope = scope.failing if ActiveModel::Type::Boolean.new.cast(params[:failing])
          scope = scope.where(active: ActiveModel::Type::Boolean.new.cast(params[:active])) if params[:active].present?
          endpoints, meta = paginate(scope)
          render_data(endpoints.map(&:as_staff_json), meta: meta)
        end

        # GET /staff/partner_endpoints/stats?days=7: delivery figures per endpoint (PartnerEvents::Stats).
        def stats
          days = params.fetch(:days, 7).to_i.clamp(1, 90)
          stats = PartnerEvents::Stats.new(since: days.days.ago)
          render_data(stats.rows.map(&:as_json), meta: { days: days, **stats.totals })
        end

        # GET /staff/partner_endpoints/:id
        def show
          endpoint = PartnerEndpoint.find(params[:id])
          render_data(endpoint.as_staff_json.merge(health: PartnerEvents::Endpoints.health(endpoint),
                                                   recent_deliveries: endpoint.partner_deliveries.recent.limit(20).map(&:as_staff_json)))
        end

        # POST /staff/customers/:customer_id/partner_endpoint {"endpoint": {"url", "event_types": [...]}}:
        # the response carries the secret, once.
        def create
          attrs = params.require(:endpoint).permit(:url, event_types: [])
          endpoint = PartnerEvents::Endpoints.register!(customer, url: attrs.require(:url), event_types: attrs[:event_types] || [],
                                                                  by: Crateline::Current.actor)
          render_data(endpoint.as_staff_json.merge(secret: endpoint.secret), status: :created)
        rescue PartnerEvents::Endpoints::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # PATCH /staff/partner_endpoints/:id {"endpoint": {"url", "event_types": [...]}}
        def update
          endpoint = PartnerEndpoint.find(params[:id])
          attrs = params.require(:endpoint).permit(:url, event_types: [])
          endpoint.update!(attrs.to_h.symbolize_keys)
          render_data(endpoint.as_staff_json)
        end

        # POST /staff/partner_endpoints/:id/rotate_secret: the new secret, once. Deliveries are signed with
        # it from the next attempt on; the partner must switch at once.
        def rotate_secret
          endpoint = PartnerEndpoint.find(params[:id])
          secret = endpoint.rotate_secret!
          render_data(endpoint.as_staff_json.merge(secret: secret))
        end

        # POST /staff/partner_endpoints/:id/pause {"reason": "..."} and /resume
        def pause
          endpoint = PartnerEndpoint.find(params[:id])
          endpoint.pause!(params.require(:reason))
          render_data(endpoint.as_staff_json)
        end

        def resume
          endpoint = PartnerEndpoint.find(params[:id])
          endpoint.resume!
          render_data(endpoint.as_staff_json)
        end

        # POST /staff/partner_endpoints/:id/ping: a signed test event, sent now; the partner's answer.
        def ping
          render_data(PartnerEvents::Ping.call(PartnerEndpoint.find(params[:id])).as_json)
        end

        # POST /staff/partner_endpoints/:id/backfill {"since": "2026-11-01T00:00:00Z"}: the customer's orders
        # as they are now, for a partner starting from nothing (PartnerEvents::Backfill).
        def backfill
          endpoint = PartnerEndpoint.find(params[:id])
          since = time_param(:since) || Crateline::Errors.raise!(:bad_request, "since is required", fields: { "since" => ["is required"] })
          events = PartnerEvents::Backfill.call(endpoint, since: since)
          render_data({ partner_endpoint_id: endpoint.id, recorded: events.size,
                        by_type: events.group_by(&:event_type).transform_values(&:size) })
        rescue PartnerEvents::Backfill::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # DELETE /staff/partner_endpoints/:id: pending events are given up.
        def destroy
          endpoint = PartnerEndpoint.find(params[:id])
          PartnerEvents::Endpoints.remove!(endpoint)
          render_data(endpoint.reload.as_staff_json)
        end
      end
    end
  end
end
