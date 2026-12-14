module Api
  module V1
    # Lines of a draft order: /orders/:order_id/lines.
    class OrderLinesController < BaseController
      def create
        order = draft_order
        line = order.order_lines.create!(params.require(:line).permit(:product_id, :quantity))
        save_total(order)
        render_data(OrderSerializer.line(line), status: :created)
      end

      def update
        order = draft_order
        line = order.order_lines.find(params[:id])
        line.update!(params.require(:line).permit(:quantity))
        save_total(order)
        render_data(OrderSerializer.line(line))
      end

      def destroy
        order = draft_order
        order.order_lines.find(params[:id]).destroy!
        save_total(order)
        head :no_content
      end

      private

      def draft_order
        order = scoped(Order.all).find(params[:order_id])
        Crateline::Errors.raise!(:conflict, "order #{order.id} is #{order.status}; only draft orders change") unless order.draft?
        order
      end

      def save_total(order)
        order.order_lines.reset
        order.recalculate_total
        order.save!
      end
    end
  end
end
