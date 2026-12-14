module Api
  module V1
    module Staff
      # A customer's feature flags (ADR 0006): every declared flag with its state, and a toggle.
      class FlagsController < BaseController
        def index
          on = FeatureFlag.where(customer_id: customer.id, enabled: true).pluck(:name).to_set
          render_data(Crateline::Flags.declared.keys.map { |name| { name: name, enabled: on.include?(name) } })
        end

        # PUT /staff/customers/:customer_id/flags/:name {"enabled": true|false}
        def update
          enabled = ActiveModel::Type::Boolean.new.cast(params.require(:enabled))
          Crateline::Flags.set!(params[:name], customer, enabled)
          render_data({ name: params[:name], enabled: enabled })
        rescue Crateline::Flags::Undeclared => e
          Crateline::Errors.raise!(:not_found, e.message)
        end
      end
    end
  end
end
