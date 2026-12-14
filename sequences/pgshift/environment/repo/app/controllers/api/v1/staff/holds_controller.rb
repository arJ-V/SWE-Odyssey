module Api
  module V1
    module Staff
      # Credit holds (ADR 0008): the list, the review worklist, placing a hold and lifting one.
      class HoldsController < BaseController
        # GET /staff/holds?state=current|lifted&reason=&customer_id=
        def index
          scope = CreditHold.includes(:customer).order(placed_at: :desc, id: :desc)
          scope = case params.fetch(:state, "current")
                  when "current" then scope.current
                  when "lifted" then scope.lifted
                  when "all" then scope
                  else Crateline::Errors.raise!(:bad_request, "state must be current, lifted or all", fields: { "state" => ["is not known"] })
                  end
          scope = scope.where(reason: params[:reason]) if params[:reason].present?
          scope = scope.for_customer(params[:customer_id]) if params[:customer_id].present?
          holds, meta = paginate(scope)
          render_data(holds.map(&:as_staff_json), meta: meta)
        end

        # GET /staff/holds/review: open holds due for review and the customers to consider holding.
        def review
          due = CreditHold.due_for_review.includes(:customer).order(:review_on)
          candidates = Credit::HoldReview.new(today: Date.current).candidates
          render_data({ due_for_review: due.map(&:as_staff_json), candidates: candidates.map(&:as_json) })
        end

        # POST /staff/customers/:customer_id/holds {"hold": {"reason", "note", "review_on"}}
        def create
          attrs = params.require(:hold).permit(:reason, :note, :review_on)
          reason = attrs.require(:reason)
          if reason == "legacy" || !CreditHold::REASONS.include?(reason)
            Crateline::Errors.raise!(:validation_failed, "reason must be one of #{(CreditHold::REASONS - %w[legacy]).join(', ')}",
                                     fields: { "reason" => ["is not a reason"] })
          end
          before = CreditHold.current.find_by(customer_id: customer.id)
          hold = Credit::Holds.place!(customer, reason: reason, note: attrs[:note], review_on: date(attrs[:review_on]),
                                      by: Crateline::Current.actor)
          render_data(hold.as_staff_json, status: before ? :ok : :created)
        rescue Credit::Holds::NotAllowed => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        # PATCH /staff/holds/:id {"hold": {"note", "review_on"}}: credit control's notes on an open hold.
        def update
          hold = CreditHold.current.find(params[:id])
          attrs = params.require(:hold).permit(:note, :review_on)
          changes = {}
          changes[:note] = attrs[:note] if attrs.key?(:note)
          changes[:review_on] = date(attrs[:review_on]) if attrs.key?(:review_on)
          hold.update!(changes)
          render_data(hold.as_staff_json)
        end

        # POST /staff/holds/:id/release {"note": "..."}
        def release
          hold = CreditHold.find(params[:id])
          Credit::Holds.release!(hold, by: Crateline::Current.actor, note: params[:note])
          render_data(hold.reload.as_staff_json)
        rescue Credit::Holds::NotAllowed => e
          Crateline::Errors.raise!(:conflict, e.message)
        end

        private

        def date(value)
          value.presence && Date.iso8601(value)
        rescue Date::Error
          Crateline::Errors.raise!(:validation_failed, "review_on must be a date (YYYY-MM-DD)", fields: { "review_on" => ["is not a date"] })
        end
      end
    end
  end
end
