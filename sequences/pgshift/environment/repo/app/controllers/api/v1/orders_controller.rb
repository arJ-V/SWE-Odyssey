module Api
  module V1
    class OrdersController < BaseController
      def index
        orders, meta = ActiveRecord::Base.connected_to(role: :reading) do
          paginate(filtered(scoped(Order.includes(:customer)).order(placed_at: :desc, id: :desc)))
        end
        render_data(OrderSerializer.many(orders), meta: meta)
      end

      def show
        render_data(OrderSerializer.one(find_order))
      end

      # A draft order for the key's customer (a staff key names customer_id).
      def create
        customer_id = staff? ? params.require(:order).require(:customer_id) : current_key.customer_id
        order = Order.create!(customer: Customer.find(customer_id), status: "draft", placed_at: Time.current,
                              reference: params.require(:order).require(:reference))
        render_data(OrderSerializer.one(order), status: :created)
      end

      def update
        order = find_order
        order.update!(params.require(:order).permit(:reference))
        render_data(OrderSerializer.one(order))
      end

      def submit
        order = Orders::Submit.call(find_order)
        render_data(OrderSerializer.one(order))
      end

      def bulk_cancel
        ids = Array(params.require(:ids)).map(&:to_i)
        unless staff? || Crateline::Flags.enabled?(:bulk_cancel, current_key.customer)
          Crateline::Errors.raise!(:forbidden, "bulk cancel is not enabled for this customer")
        end
        cancelled = Orders::BulkCancel.call(ids: ids, customer_id: staff? ? nil : current_key.customer_id)
        render_data({ cancelled: cancelled })
      end

      def picking_list
        require_staff!
        render_data(Orders::PickingList.call(find_order))
      end

      private

      def find_order
        scoped(Order.includes(:customer, order_lines: :product)).find(params[:id])
      end

      def filtered(scope)
        scope = scope.where(status: params[:status]) if params[:status].present?
        scope = scope.where(reference: params[:reference]) if params[:reference].present?
        scope = scope.where(customer_id: params[:customer_id]) if staff? && params[:customer_id].present?
        scope = scope.where(placed_at: time_param(:placed_after)..) if params[:placed_after].present?
        scope = scope.where(placed_at: ..time_param(:placed_before)) if params[:placed_before].present?
        scope
      end
    end
  end
end
