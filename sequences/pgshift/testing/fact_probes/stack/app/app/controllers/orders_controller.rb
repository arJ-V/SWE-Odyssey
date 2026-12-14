class OrdersController < ApplicationController
  def show
    order = Order.find(params[:id])
    render json: { data: order.attributes.merge("backend_pid" => Order.connection.select_value("select pg_backend_pid()")) }
  end

  def update
    order = Order.find(params[:id])
    tx_tagged { order.update!(note: params[:note]) }
    render json: { data: { id: order.id } }
  end
end
