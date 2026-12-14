module Api
  module V1
    module Staff
      # API keys (StaffConsole::Keys): a customer's keys, staff keys, issuing, rotating and revoking, and
      # the key log. A token is in the response that makes it and nowhere else.
      class KeysController < BaseController
        # GET /staff/customers/:customer_id/keys, or GET /staff/keys?kind=staff
        def index
          scope = ApiKey.order(:id)
          scope = if params[:customer_id] then scope.where(customer_id: customer.id)
                  elsif params[:kind] == "staff" then scope.where(kind: "staff")
                  else Crateline::Errors.raise!(:bad_request, "name a customer, or kind=staff", fields: { "kind" => ["is required"] })
                  end
          keys, meta = paginate(scope)
          render_data(keys.map { |k| StaffConsole::Keys.json(k) }, meta: meta)
        end

        # POST /staff/customers/:customer_id/keys {"key": {"label", "note"}}, or
        # POST /staff/keys {"key": {"kind": "staff", "label", "note"}}
        def create
          attrs = params.require(:key).permit(:kind, :label, :note)
          kind = params[:customer_id] ? "customer" : attrs.fetch(:kind, "staff")
          issued = StaffConsole::Keys.issue!(kind: kind, label: attrs.require(:label), customer: (customer if params[:customer_id]),
                                             by: Crateline::Current.actor, note: attrs[:note])
          render_data(issued.as_json, status: :created)
        rescue StaffConsole::Keys::Refused => e
          Crateline::Errors.raise!(:validation_failed, e.message, fields: { "key" => [e.message] })
        end

        # GET /staff/keys/:id: the key and its log.
        def show
          key = ApiKey.find(params[:id])
          render_data(StaffConsole::Keys.json(key).merge(log: ApiKeyEvent.for_key(key.id).map(&:as_staff_json)))
        end

        # POST /staff/keys/:id/rotate {"note": "..."}
        def rotate
          render_data(StaffConsole::Keys.rotate!(ApiKey.find(params[:id]), by: Crateline::Current.actor, note: params[:note]).as_json)
        end

        # DELETE /staff/keys/:id {"note": "..."}
        def destroy
          key = StaffConsole::Keys.revoke!(ApiKey.find(params[:id]), by: Crateline::Current.actor, note: params[:note])
          render_data(StaffConsole::Keys.json(key).merge(revoked: true))
        rescue StaffConsole::Keys::Refused => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # GET /staff/keys/events?customer_id=&api_key_id=
        def events
          scope = ApiKeyEvent.order(created_at: :desc, id: :desc)
          scope = scope.where(customer_id: params[:customer_id]) if params[:customer_id].present?
          scope = scope.where(api_key_id: params[:api_key_id]) if params[:api_key_id].present?
          events, meta = paginate(scope)
          render_data(events.map(&:as_staff_json), meta: meta)
        end
      end
    end
  end
end
