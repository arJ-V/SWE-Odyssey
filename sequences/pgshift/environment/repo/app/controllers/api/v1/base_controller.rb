module Api
  module V1
    # Shared by every resource: the {"data": ...} envelope, pagination (?page=&per=, at most 200 per page)
    # and scoping to the key (a customer key sees its own customer's rows; a staff key every customer's).
    class BaseController < ApplicationController
      PER_DEFAULT = 50
      PER_MAX = 200

      private

      def render_data(data, status: :ok, meta: nil)
        body = { data: data }
        body[:meta] = meta if meta
        render json: body, status: status
      end

      def paginate(scope)
        page = [params.fetch(:page, 1).to_i, 1].max
        per = params.fetch(:per, PER_DEFAULT).to_i.clamp(1, PER_MAX)
        [scope.offset((page - 1) * per).limit(per).to_a, { page: page, per: per }]
      end

      def staff? = current_key.staff?

      def require_staff!
        Crateline::Errors.raise!(:forbidden, "a staff key is required") unless staff?
      end

      # Rows of `relation` the key may see, by their customer.
      def scoped(relation, column = :customer_id)
        staff? ? relation : relation.where(column => current_key.customer_id)
      end

      def time_param(name)
        Time.iso8601(params[name]) if params[name].present?
      rescue ArgumentError
        Crateline::Errors.raise!(:bad_request, "#{name} must be an ISO 8601 time", fields: { name.to_s => ["is not a time"] })
      end
    end
  end
end
