class RepriceOrderJob < ApplicationJob
  def perform(order_id:)
    Orders::Reprice.call(Order.find(order_id))
  end
end
