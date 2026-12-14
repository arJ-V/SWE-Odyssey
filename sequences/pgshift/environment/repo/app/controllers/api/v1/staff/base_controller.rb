module Api
  module V1
    module Staff
      # The staff console's API (/api/v1/staff, docs/api.md): staff keys only.
      class BaseController < Api::V1::BaseController
        before_action :require_staff!

        private

        def customer = @customer ||= Customer.find(params[:customer_id])
      end
    end
  end
end
