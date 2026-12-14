module Api
  module V1
    class CustomersController < BaseController
      PERMITTED = %i[name legal_name email region contact_name contact_phone].freeze
      STAFF_ONLY = %i[account_code status credit_limit_cents].freeze

      def index
        customers, meta = ActiveRecord::Base.connected_to(role: :reading) do
          scope = scoped(Customer.order(:id), :id)
          scope = scope.where(region: params[:region]) if params[:region].present?
          scope = scope.where(status: params[:status]) if params[:status].present?
          paginate(scope)
        end
        render_data(CustomerSerializer.many(customers), meta: meta)
      end

      # One customer, with what it owes as of the last balance refresh (credit control's cache).
      def show
        customer = find_customer
        render_data(CustomerSerializer.one(customer).merge(outstanding_cents: CustomerBalance.for(customer).outstanding_cents))
      end

      def create
        require_staff!
        customer = Customer.create!(customer_params(PERMITTED + STAFF_ONLY))
        render_data(CustomerSerializer.one(customer), status: :created)
      end

      def update
        customer = find_customer
        customer.update!(customer_params(staff? ? PERMITTED + STAFF_ONLY - [:account_code] : PERMITTED))
        render_data(CustomerSerializer.one(customer))
      end

      private

      def find_customer = scoped(Customer.all, :id).find(params[:id])

      def customer_params(fields)
        params.require(:customer).permit(*fields)
      end
    end
  end
end
